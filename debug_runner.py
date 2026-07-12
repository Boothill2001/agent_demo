"""
DEBUG RUNNER — Chạy 1 ticket với FULL visibility vào mọi bước.
Mục đích: Hiểu cặn kẽ data chạy qua pipeline như đang debug production.

Usage:
    python debug_runner.py                    # Chạy ticket mặc định
    python debug_runner.py --ticket 3         # Chạy ticket #3 (safety)
    python debug_runner.py --custom           # Nhập ticket thủ công

Mỗi bước sẽ in:
- INPUT: data gì đi vào node
- PROMPT: prompt gửi cho LLM (exact text)
- RAW RESPONSE: LLM trả về gì (raw text)
- PARSED: data sau khi parse
- TOOL CALLS: tool nào được gọi, params gì, trả về gì
- TIMING: mỗi bước tốn bao nhiêu ms
- OUTPUT: data gì đi ra khỏi node → feed vào node kế

INTERVIEW NOTE — Tại sao debug visibility quan trọng:
  Traditional software: input → deterministic logic → output. Debug = read code.
  AI systems: input → LLM (non-deterministic) → output. Debug = trace REASONING.
  Cùng 1 ticket, chạy 2 lần có thể cho 2 classification khác nhau.
  → Cần log MỌI THỨ: prompt sent, response received, parsing result, tool calls.
  → Production: ship logs này lên ELK/Datadog, query khi incident xảy ra.
"""

import json
import time
import sys
import argparse
from datetime import datetime

from config import client, MODEL
from tools import TOOL_MAP, TOOL_DEFINITIONS
from seed_data import SAMPLE_TICKETS, PARENT_PROFILES
from models import init_db

# ═══════════════════════════════════════════════════════════════
# COLORS for terminal output
# ═══════════════════════════════════════════════════════════════
class C:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    END = '\033[0m'

def banner(text, color=C.HEADER):
    w = 70
    print(f"\n{color}{'═'*w}")
    print(f"  {text}")
    print(f"{'═'*w}{C.END}")

def section(text):
    print(f"\n{C.BOLD}{C.CYAN}┌─── {text} ───┐{C.END}")

def field(label, value, indent=1):
    pad = "│  " * indent
    if isinstance(value, (dict, list)):
        value = json.dumps(value, indent=2, ensure_ascii=False)
    print(f"{C.DIM}{pad}{C.END}{C.YELLOW}{label}:{C.END} {value}")

def arrow(text):
    print(f"\n{C.GREEN}  ▼ {text}{C.END}\n")

def prompt_block(text):
    print(f"{C.DIM}│  ┌── PROMPT ──────────────────────────────────────┐{C.END}")
    for line in text.split('\n'):
        print(f"{C.DIM}│  │{C.END} {line}")
    print(f"{C.DIM}│  └────────────────────────────────────────────────┘{C.END}")

def response_block(text):
    print(f"{C.DIM}│  ┌── RAW LLM RESPONSE ────────────────────────────┐{C.END}")
    for line in str(text).split('\n'):
        print(f"{C.DIM}│  │{C.END} {C.GREEN}{line}{C.END}")
    print(f"{C.DIM}│  └────────────────────────────────────────────────┘{C.END}")


# ═══════════════════════════════════════════════════════════════
# NODE 1: CLASSIFY — LLM phân loại ticket
# ═══════════════════════════════════════════════════════════════
def debug_classify(subject, message):
    """
    INTERVIEW DEEP DIVE — Classification Node:
    - Dùng structured output (JSON mode) để force LLM trả format chuẩn
    - temperature=0 cho deterministic output (classification cần consistency)
    - Fallback: nếu JSON parse fail → default medium risk (safe default)
    - Production: thêm retry logic + validate against allowed enum values
    """
    banner("NODE 1: CLASSIFY", C.BLUE)

    section("INPUT DATA")
    field("subject", subject)
    field("message", message)
    field("message_length", f"{len(message)} chars")

    system_prompt = """You are a ticket classifier for TeenCare, a parenting/edtech platform.
Classify the support ticket into:
- category: one of [billing, safety, scheduling, complaint, general]
- risk_level: one of [low, medium, high]

Risk assessment rules:
- HIGH: child safety issues, legal threats, data privacy concerns, angry premium users
- MEDIUM: refund requests, complaints, technical issues affecting many users
- LOW: simple questions, scheduling changes, positive feedback

Respond in JSON format: {"category": "...", "risk_level": "...", "reasoning": "..."}"""

    user_prompt = f"Subject: {subject}\nMessage: {message}"

    section("LLM CALL")
    field("model", MODEL)
    field("temperature", 0)
    field("system_prompt_length", f"{len(system_prompt)} chars")
    prompt_block(system_prompt)

    arrow("Sending to LLM...")
    start = time.time()

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0,
    )

    latency = (time.time() - start) * 1000

    section("LLM RESPONSE")
    raw = response.choices[0].message.content
    field("latency", f"{latency:.0f}ms")
    field("tokens_prompt", response.usage.prompt_tokens if response.usage else "?")
    field("tokens_completion", response.usage.completion_tokens if response.usage else "?")
    field("tokens_total", response.usage.total_tokens if response.usage else "?")
    field("finish_reason", response.choices[0].finish_reason)
    response_block(raw)

    section("PARSE RESULT")
    try:
        result = json.loads(raw)
        field("parse_status", f"{C.GREEN}SUCCESS{C.END}")
        field("category", result.get("category"))
        field("risk_level", result.get("risk_level"))
        field("reasoning", result.get("reasoning"))
    except json.JSONDecodeError as e:
        result = {"category": "general", "risk_level": "medium", "reasoning": "Parse failed"}
        field("parse_status", f"{C.RED}FAILED — {e}{C.END}")
        field("fallback", result)

    arrow(f"OUTPUT → category={result['category']}, risk={result['risk_level']}")
    return result


# ═══════════════════════════════════════════════════════════════
# NODE 2: ENRICH — Tool Calling (gather context)
# ═══════════════════════════════════════════════════════════════
def debug_enrich(subject, message, parent_id, category, risk_level):
    """
    INTERVIEW DEEP DIVE — Enrichment via Tools:
    - Tools = how agent interacts with external systems
    - Mỗi tool call = 1 "skill" agent có thể dùng
    - Agent DECIDES which tools based on context (not hardcoded sequence)
    - Production: tools hit real APIs (CRM, DB, search index)

    Q: "Tại sao tách tool calling ra riêng thay vì nhét vào prompt?"
    A: "Separation of concerns. LLM handles reasoning, tools handle data access.
       Thêm tool mới = thêm 1 function, không cần đổi agent logic.
       Mỗi tool có latency riêng — dễ profile bottleneck."
    """
    banner("NODE 2: ENRICH (Tool Calling)", C.BLUE)

    tool_results = {}

    # Tool 1: Search FAQ
    section("TOOL CALL 1: search_faq")
    query = subject + " " + message[:50]
    field("function", "search_faq")
    field("params", {"query": query})
    start = time.time()
    faq_result = TOOL_MAP["search_faq"](query)
    latency = (time.time() - start) * 1000
    field("latency", f"{latency:.1f}ms")
    field("result", faq_result)
    tool_results["faq"] = faq_result

    # Tool 2: Get Parent Profile
    section("TOOL CALL 2: get_parent_profile")
    field("function", "get_parent_profile")
    field("params", {"parent_id": parent_id})
    start = time.time()
    profile_result = TOOL_MAP["get_parent_profile"](parent_id)
    latency = (time.time() - start) * 1000
    field("latency", f"{latency:.1f}ms")
    field("result", profile_result)
    tool_results["profile"] = profile_result

    # Tool 3: Check Escalation Rules
    section("TOOL CALL 3: check_escalation_rules")
    field("function", "check_escalation_rules")
    field("params", {"category": category, "risk_level": risk_level, "parent_id": parent_id})
    start = time.time()
    escalation_result = TOOL_MAP["check_escalation_rules"](category, risk_level, parent_id)
    latency = (time.time() - start) * 1000
    field("latency", f"{latency:.1f}ms")
    field("result", escalation_result)
    tool_results["escalation"] = escalation_result

    section("ENRICHMENT SUMMARY")
    faq_found = tool_results["faq"].get("found", False)
    profile = tool_results["profile"].get("profile", {})
    field("faq_matched", f"{C.GREEN}YES{C.END}" if faq_found else f"{C.RED}NO{C.END}")
    if faq_found:
        for f in tool_results["faq"]["results"]:
            field("  faq_answer", f["answer"][:80] + "...")
    field("customer_tier", profile.get("tier", "unknown"))
    field("customer_tenure", f"{profile.get('tenure_months', '?')} months")
    field("churn_risk", profile.get("churn_risk", "unknown"))
    field("should_escalate", escalation_result.get("should_escalate"))
    field("escalation_reasons", escalation_result.get("reasons"))

    arrow(f"OUTPUT → {len(tool_results)} tool results collected, escalate={escalation_result.get('should_escalate')}")
    return tool_results


# ═══════════════════════════════════════════════════════════════
# NODE 3: DRAFT RESPONSE — LLM generates reply
# ═══════════════════════════════════════════════════════════════
def debug_draft(subject, message, category, risk_level, tool_results):
    """
    INTERVIEW DEEP DIVE — Response Drafting:
    - Prompt includes ALL context from previous nodes (classification + tools)
    - temperature=0.3 cho chút creativity nhưng vẫn consistent
    - FAQ answers được inject vào prompt → agent dùng knowledge base
    - Profile data → personalization (gọi tên, mention tier)

    Q: "Sao không dùng RAG thay vì inject FAQ vào prompt?"
    A: "Depends on scale. FAQ < 100 items → inject trực tiếp (simple, fast).
       Knowledge base > 1000 docs → cần RAG (embedding + vector search).
       Chọn giải pháp đơn giản nhất mà solve được problem."
    """
    banner("NODE 3: DRAFT RESPONSE", C.BLUE)

    section("CONTEXT ASSEMBLY")
    faq_context = ""
    if tool_results.get("faq", {}).get("found"):
        faqs = tool_results["faq"]["results"]
        faq_context = "\n".join([f"- {f['question']}: {f['answer']}" for f in faqs])
    field("faq_context", faq_context if faq_context else "(none)")

    profile = tool_results.get("profile", {}).get("profile", {})
    profile_context = f"Customer: {profile.get('name', 'Unknown')}, Tier: {profile.get('tier', 'basic')}, Tenure: {profile.get('tenure_months', 0)} months"
    field("profile_context", profile_context)

    system_prompt = f"""You are a support agent for TeenCare (parenting/edtech platform).
Draft a helpful, empathetic response to this parent's ticket.

Context:
- Ticket category: {category}
- Risk level: {risk_level}
- {profile_context}
- Relevant FAQ info: {faq_context if faq_context else 'None found'}

Guidelines:
- Be warm and professional
- If FAQ has the answer, use it but personalize
- For high-risk: acknowledge urgency, promise escalation to specialist
- For premium users: mention their valued membership
- Keep response concise (2-4 sentences max)

Also provide your reasoning for the response approach in 1 sentence.

Respond in JSON: {{"response": "...", "reasoning": "..."}}"""

    section("LLM CALL")
    field("model", MODEL)
    field("temperature", 0.3)
    field("total_prompt_length", f"{len(system_prompt)} chars")
    prompt_block(system_prompt)

    arrow("Sending to LLM...")
    start = time.time()

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Subject: {subject}\nMessage: {message}"}
        ],
        temperature=0.3,
    )

    latency = (time.time() - start) * 1000

    section("LLM RESPONSE")
    raw = response.choices[0].message.content
    field("latency", f"{latency:.0f}ms")
    field("tokens_total", response.usage.total_tokens if response.usage else "?")
    response_block(raw)

    section("PARSE RESULT")
    try:
        result = json.loads(raw)
        field("parse_status", f"{C.GREEN}SUCCESS{C.END}")
        field("response", result.get("response"))
        field("reasoning", result.get("reasoning"))
    except json.JSONDecodeError:
        result = {"response": raw, "reasoning": "Parse failed"}
        field("parse_status", f"{C.RED}FAILED{C.END}")

    arrow(f"OUTPUT → response={len(result['response'])} chars")
    return result


# ═══════════════════════════════════════════════════════════════
# NODE 4: ROUTE — Conditional routing decision
# ═══════════════════════════════════════════════════════════════
def debug_route(category, risk_level, tool_results):
    """
    INTERVIEW DEEP DIVE — Routing Logic:
    - Đây là CONDITIONAL EDGE trong graph (LangGraph concept)
    - Không dùng LLM — pure business logic (deterministic, fast, auditable)
    - Tại sao không dùng LLM để route? → Business rules cần 100% predictable
    - LLM cho routing = non-deterministic = safety ticket có thể bị auto-send

    Q: "Khi nào dùng LLM vs business rules cho routing?"
    A: "Rules cho high-stakes binary decisions (escalate or not).
       LLM cho nuanced decisions (which specialist to route to).
       Never let LLM make irreversible decisions alone."
    """
    banner("NODE 4: ROUTE (Conditional Edge)", C.BLUE)

    section("ROUTING INPUT")
    escalation = tool_results.get("escalation", {})
    field("category", category)
    field("risk_level", risk_level)
    field("escalation_check", escalation)

    section("DECISION LOGIC (no LLM — pure business rules)")
    should_escalate = escalation.get("should_escalate", False)
    reasons = escalation.get("reasons", [])

    print(f"  │  if should_escalate ({should_escalate}):")
    if should_escalate:
        print(f"  │    → route = {C.RED}HITL_QUEUE{C.END}")
        for r in reasons:
            print(f"  │      reason: {r}")
        decision = "hitl_queue"
    else:
        print(f"  │    → route = {C.GREEN}AUTO_SEND{C.END}")
        decision = "auto_send"

    section("ROUTING RESULT")
    field("decision", decision)
    field("reasons", reasons)

    arrow(f"OUTPUT → {decision.upper()}")
    return decision, reasons


# ═══════════════════════════════════════════════════════════════
# NODE 5: EXECUTE — Final action
# ═══════════════════════════════════════════════════════════════
def debug_execute(decision, ai_response, reasons):
    banner("NODE 5: EXECUTE", C.BLUE)

    section("ACTION")
    if decision == "auto_send":
        field("action", f"{C.GREEN}AUTO-SEND response to parent{C.END}")
        field("response_sent", ai_response)
        print(f"\n  {C.GREEN}✓ Response delivered to parent inbox{C.END}")
    else:
        field("action", f"{C.YELLOW}ADD TO HITL QUEUE for human review{C.END}")
        field("ai_draft", ai_response)
        field("escalation_reasons", reasons)
        print(f"\n  {C.YELLOW}⏳ Waiting for human reviewer to approve/reject{C.END}")


# ═══════════════════════════════════════════════════════════════
# FULL PIPELINE EXECUTION
# ═══════════════════════════════════════════════════════════════
def run_debug_pipeline(ticket_data):
    pipeline_start = time.time()

    banner(f"PIPELINE START — {datetime.now().isoformat()}", C.HEADER)
    print(f"\n  Processing ticket from parent {ticket_data['parent_id']}")
    print(f"  Subject: {ticket_data['subject']}")
    print(f"  Message: {ticket_data['message'][:100]}...")

    # Node 1: Classify
    classification = debug_classify(ticket_data["subject"], ticket_data["message"])

    # Node 2: Enrich
    tool_results = debug_enrich(
        ticket_data["subject"], ticket_data["message"],
        ticket_data["parent_id"],
        classification["category"], classification["risk_level"]
    )

    # Node 3: Draft
    draft = debug_draft(
        ticket_data["subject"], ticket_data["message"],
        classification["category"], classification["risk_level"],
        tool_results
    )

    # Node 4: Route
    decision, reasons = debug_route(
        classification["category"], classification["risk_level"],
        tool_results
    )

    # Node 5: Execute
    debug_execute(decision, draft["response"], reasons)

    # Summary
    total_time = (time.time() - pipeline_start) * 1000
    banner("PIPELINE COMPLETE", C.GREEN)
    print(f"""
  {C.BOLD}SUMMARY:{C.END}
  ├── Category:     {classification['category']}
  ├── Risk Level:   {classification['risk_level']}
  ├── Route:        {decision}
  ├── Total Time:   {total_time:.0f}ms
  └── Response:     {draft['response'][:80]}...

  {C.BOLD}DATA FLOW:{C.END}
  Ticket → [CLASSIFY: {classification['category']}/{classification['risk_level']}]
         → [ENRICH: {len(tool_results)} tools called]
         → [DRAFT: {len(draft['response'])} char response]
         → [ROUTE: {decision}]
         → [EXECUTE: {'sent' if decision == 'auto_send' else 'queued'}]
""")


def main():
    init_db()

    parser = argparse.ArgumentParser(description="Debug Runner — trace data through agent pipeline")
    parser.add_argument("--ticket", type=int, default=None, help="Ticket index (0-9) from sample data")
    parser.add_argument("--custom", action="store_true", help="Enter custom ticket data")
    args = parser.parse_args()

    if args.custom:
        print("\n  Enter custom ticket data:")
        parent_id = input("  Parent ID (e.g. P001): ").strip() or "P001"
        subject = input("  Subject: ").strip() or "Test ticket"
        message = input("  Message: ").strip() or "This is a test message"
        ticket_data = {"parent_id": parent_id, "subject": subject, "message": message}
    elif args.ticket is not None:
        idx = max(0, min(args.ticket, len(SAMPLE_TICKETS) - 1))
        ticket_data = SAMPLE_TICKETS[idx]
    else:
        # Default: safety ticket (most interesting for demo)
        ticket_data = SAMPLE_TICKETS[2]  # "URGENT - Inappropriate content"

    print(f"\n{'='*70}")
    print(f"  AVAILABLE SAMPLE TICKETS:")
    print(f"{'='*70}")
    for i, t in enumerate(SAMPLE_TICKETS):
        marker = " ◀ SELECTED" if t == ticket_data else ""
        print(f"  [{i}] {t['parent_id']} — {t['subject']}{marker}")
    print(f"{'='*70}")
    print(f"  Run: python debug_runner.py --ticket N")
    print(f"{'='*70}\n")

    run_debug_pipeline(ticket_data)


if __name__ == "__main__":
    main()
