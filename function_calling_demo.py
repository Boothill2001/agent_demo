"""
REAL FUNCTION CALLING DEMO — Agent dùng OpenAI function calling API thật.

Đây là cách LLM QUYẾT ĐỊNH gọi tool nào, với params gì — không phải
hardcode sequence. LLM nhìn tool definitions + user message → tự chọn.

Usage:
    python function_calling_demo.py

INTERVIEW DEEP DIVE — Function Calling vs Hardcoded Tools:
  Hardcoded: luôn gọi search_faq → get_profile → check_rules (sequence cố định)
  Function calling: LLM XEM context → CHỌN tools phù hợp → có thể gọi 1, 2, hoặc cả 3

  Ví dụ:
  - "How to access reports?" → LLM chỉ gọi search_faq (đủ rồi)
  - "I want a refund NOW" → LLM gọi get_profile (check tier) + check_rules (check escalation)
  - Safety issue → LLM gọi cả 3 tools

Q: "Function calling hoạt động thế nào under the hood?"
A: "1) Gửi tool definitions (JSON schema) cùng với messages cho LLM
    2) LLM response có thể là text HOẶC tool_calls (tên function + arguments)
    3) App execute function locally → trả result về cho LLM
    4) LLM dùng tool results để generate final response
    Vòng lặp này gọi là 'agentic loop' — LLM plan → act → observe → respond"

Q: "Khác gì so với RAG?"
A: "RAG = retrieve relevant docs TRƯỚC khi gọi LLM (1 lần, upfront).
    Function calling = LLM QUYẾT ĐỊNH lấy data gì TRONG LÚC reasoning (multi-turn).
    RAG đơn giản hơn, function calling linh hoạt hơn.
    Production thường dùng CẢ HAI: RAG cho knowledge base + function calling cho actions."
"""

import json
import time
from config import client, MODEL
from tools import TOOL_DEFINITIONS, TOOL_MAP

# Colors
class C:
    H = '\033[95m'; B = '\033[94m'; G = '\033[92m'; Y = '\033[93m'; R = '\033[91m'
    BOLD = '\033[1m'; DIM = '\033[2m'; END = '\033[0m'


def run_function_calling_demo(subject: str, message: str, parent_id: str):
    print(f"\n{C.H}{'='*70}")
    print(f"  FUNCTION CALLING DEMO — LLM decides which tools to call")
    print(f"{'='*70}{C.END}\n")

    print(f"{C.BOLD}Input:{C.END}")
    print(f"  Subject:   {subject}")
    print(f"  Message:   {message}")
    print(f"  Parent ID: {parent_id}\n")

    # Step 1: Send message + tool definitions to LLM
    print(f"{C.B}━━━ STEP 1: Send to LLM with tool definitions ━━━{C.END}\n")
    print(f"  Sending {len(TOOL_DEFINITIONS)} tool definitions:")
    for td in TOOL_DEFINITIONS:
        func = td["function"]
        params = list(func["parameters"]["properties"].keys())
        print(f"    • {func['name']}({', '.join(params)})")
    print()

    messages = [
        {"role": "system", "content": f"""You are a TeenCare support agent. Analyze this ticket and use the available tools to:
1. Search FAQ for relevant answers
2. Get the parent's profile (parent_id: {parent_id})
3. Check escalation rules based on your assessment

After gathering information, provide a helpful response.
Classify the ticket first: category (billing/safety/scheduling/complaint/general) and risk (low/medium/high)."""},
        {"role": "user", "content": f"Subject: {subject}\nMessage: {message}"}
    ]

    start = time.time()
    response = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        tools=TOOL_DEFINITIONS,
        tool_choice="auto",  # LLM decides whether to call tools
    )
    latency = (time.time() - start) * 1000

    msg = response.choices[0].message
    print(f"  {C.DIM}LLM responded in {latency:.0f}ms{C.END}")
    print(f"  {C.DIM}Finish reason: {response.choices[0].finish_reason}{C.END}\n")

    # Step 2: Process tool calls (if any)
    if msg.tool_calls:
        print(f"{C.B}━━━ STEP 2: LLM requested {len(msg.tool_calls)} tool call(s) ━━━{C.END}\n")

        messages.append(msg)  # Add assistant message with tool_calls

        for i, tc in enumerate(msg.tool_calls):
            func_name = tc.function.name
            func_args = json.loads(tc.function.arguments)

            print(f"  {C.Y}Tool Call #{i+1}:{C.END}")
            print(f"    Function:  {func_name}")
            print(f"    Arguments: {json.dumps(func_args, ensure_ascii=False)}")
            print(f"    Call ID:   {tc.id}")

            # Execute the tool locally
            if func_name in TOOL_MAP:
                result = TOOL_MAP[func_name](**func_args)
            else:
                result = {"error": f"Unknown function: {func_name}"}

            print(f"    {C.G}Result:{C.END}    {json.dumps(result, ensure_ascii=False)[:200]}")
            print()

            # Add tool result back to conversation
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result),
            })

        # Step 3: LLM generates final response using tool results
        print(f"{C.B}━━━ STEP 3: LLM generates response using tool results ━━━{C.END}\n")

        start = time.time()
        final_response = client.chat.completions.create(
            model=MODEL,
            messages=messages,
        )
        latency2 = (time.time() - start) * 1000

        final_text = final_response.choices[0].message.content
        print(f"  {C.DIM}Final response in {latency2:.0f}ms{C.END}\n")
        print(f"  {C.G}┌── FINAL RESPONSE ──────────────────────────────────┐{C.END}")
        for line in final_text.split('\n'):
            print(f"  {C.G}│{C.END} {line}")
        print(f"  {C.G}└────────────────────────────────────────────────────┘{C.END}")

    else:
        # LLM responded directly without calling tools
        print(f"{C.B}━━━ STEP 2: LLM responded directly (no tools needed) ━━━{C.END}\n")
        print(f"  {C.G}{msg.content}{C.END}")

    # Summary
    print(f"\n{C.H}{'='*70}")
    print(f"  FUNCTION CALLING FLOW RECAP")
    print(f"{'='*70}{C.END}")
    print(f"""
  {C.BOLD}Messages exchanged:{C.END}
  1. [USER]      → ticket text + {len(TOOL_DEFINITIONS)} tool schemas
  2. [ASSISTANT]  → tool_calls: {', '.join(tc.function.name for tc in (msg.tool_calls or []))}
  3. [TOOL]      → results for each tool call
  4. [ASSISTANT]  → final response using tool context

  {C.BOLD}Key insight:{C.END}
  LLM SAW the tool definitions and CHOSE which to call.
  Different tickets → different tool selections.
  This is what makes it an "agent" — it plans its own actions.
""")


if __name__ == "__main__":
    print(f"\n{C.BOLD}Demo 1: Simple FAQ question (expect: maybe just search_faq){C.END}")
    print(f"{'-'*60}")
    run_function_calling_demo(
        "Screen time report",
        "How do I access the weekly screen time report?",
        "P002"
    )

    print(f"\n\n{'#'*70}\n")

    print(f"{C.BOLD}Demo 2: Safety issue (expect: all 3 tools called){C.END}")
    print(f"{'-'*60}")
    run_function_calling_demo(
        "URGENT - Inappropriate content",
        "My 8-year-old daughter was shown inappropriate content. I need this resolved NOW.",
        "P003"
    )
