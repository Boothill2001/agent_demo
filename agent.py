"""
INTERVIEW NOTE:
- Đây là CORE của hệ thống — state machine graph giống LangGraph nhưng viết tay
- Tại sao viết tay? → Hiểu rõ internals, dễ debug, production không phụ thuộc framework version
- Graph flow: classify → (tool calls) → draft_response → route → execute
- Mỗi node là 1 function nhận state, return state mới → pure functional, dễ test
- State = dict accumulate qua các nodes → giống LangGraph TypedDict state
- Conditional edge tại route node: low-risk → auto, high-risk → HITL

KEY INTERVIEW QUESTIONS:
Q: "Tại sao không dùng LangChain/LangGraph trực tiếp?"
A: "Trong production, tôi dùng LangGraph cho complex multi-agent scenarios.
   Nhưng cho single-agent workflows, manual graph cho tôi full control over:
   1) Error handling per node, 2) Custom retry logic, 3) No framework upgrade breaks,
   4) Easier to profile latency per step. LangGraph abstractions add value khi có
   multiple agents communicating — overkill cho linear pipelines."

Q: "Giải thích flow của agent?"
A: "State machine 4 steps:
   1. Classify: LLM phân loại ticket → category + risk. Structured output.
   2. Enrich: Gọi tools (FAQ search, parent profile) để gather context.
   3. Draft: LLM draft response dựa trên classification + tool results.
   4. Route & Execute: Business rules quyết định auto-send vs HITL queue."
"""

import json
import time
from typing import Any
from config import client, MODEL
from tools import TOOL_DEFINITIONS, TOOL_MAP
from logger import log_decision


class AgentState:
    """Mutable state object passed through the graph nodes."""

    def __init__(self, ticket_id: int, parent_id: str, subject: str, message: str):
        self.ticket_id = ticket_id
        self.parent_id = parent_id
        self.subject = subject
        self.message = message
        # Filled by nodes
        self.category = None
        self.risk_level = None
        self.tool_results = {}
        self.ai_response = None
        self.ai_reasoning = None
        self.route_decision = None  # "auto_send" or "hitl_queue"
        self.route_reasons = []


def node_classify(state: AgentState) -> AgentState:
    """Node 1: Classify ticket into category + risk level using structured output."""
    start = time.time()

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": """You are a ticket classifier for TeenCare, a parenting/edtech platform.
Classify the support ticket into:
- category: one of [billing, safety, scheduling, complaint, general]
- risk_level: one of [low, medium, high]

Risk assessment rules:
- HIGH: child safety issues, legal threats, data privacy concerns, angry premium users
- MEDIUM: refund requests, complaints, technical issues affecting many users
- LOW: simple questions, scheduling changes, positive feedback

Respond in JSON format: {"category": "...", "risk_level": "...", "reasoning": "..."}"""},
            {"role": "user", "content": f"Subject: {state.subject}\nMessage: {state.message}"}
        ],
        temperature=0,
    )

    latency = (time.time() - start) * 1000
    result_text = response.choices[0].message.content
    tokens = response.usage.total_tokens if response.usage else 0

    try:
        result = json.loads(result_text)
    except json.JSONDecodeError:
        result = {"category": "general", "risk_level": "medium", "reasoning": "Failed to parse — defaulting to medium risk"}

    state.category = result.get("category", "general")
    state.risk_level = result.get("risk_level", "medium")

    log_decision(
        ticket_id=state.ticket_id,
        node="classify",
        input_data=f"{state.subject}: {state.message[:100]}",
        output_data=json.dumps(result),
        latency_ms=latency,
        tokens_used=tokens,
    )

    return state


def node_enrich(state: AgentState) -> AgentState:
    """Node 2: Call tools to gather context — FAQ search + parent profile."""
    start = time.time()

    faq_result = TOOL_MAP["search_faq"](state.subject + " " + state.message[:50])
    state.tool_results["faq"] = faq_result

    profile_result = TOOL_MAP["get_parent_profile"](state.parent_id)
    state.tool_results["profile"] = profile_result

    escalation_result = TOOL_MAP["check_escalation_rules"](
        state.category, state.risk_level, state.parent_id
    )
    state.tool_results["escalation"] = escalation_result

    latency = (time.time() - start) * 1000
    log_decision(
        ticket_id=state.ticket_id,
        node="enrich",
        input_data=f"parent={state.parent_id}, category={state.category}",
        output_data=json.dumps(state.tool_results, default=str),
        latency_ms=latency,
        tokens_used=0,
    )

    return state


def node_draft_response(state: AgentState) -> AgentState:
    """Node 3: Draft a response using LLM with enriched context."""
    start = time.time()

    faq_context = ""
    if state.tool_results.get("faq", {}).get("found"):
        faqs = state.tool_results["faq"]["results"]
        faq_context = "\n".join([f"- {f['question']}: {f['answer']}" for f in faqs])

    profile = state.tool_results.get("profile", {}).get("profile", {})
    profile_context = f"Customer: {profile.get('name', 'Unknown')}, Tier: {profile.get('tier', 'basic')}, Tenure: {profile.get('tenure_months', 0)} months"

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": f"""You are a support agent for TeenCare (parenting/edtech platform).
Draft a helpful, empathetic response to this parent's ticket.

Context:
- Ticket category: {state.category}
- Risk level: {state.risk_level}
- {profile_context}
- Relevant FAQ info: {faq_context if faq_context else 'None found'}

Guidelines:
- Be warm and professional
- If FAQ has the answer, use it but personalize
- For high-risk: acknowledge urgency, promise escalation to specialist
- For premium users: mention their valued membership
- Keep response concise (2-4 sentences max)

Also provide your reasoning for the response approach in 1 sentence.

Respond in JSON: {{"response": "...", "reasoning": "..."}}"""},
            {"role": "user", "content": f"Subject: {state.subject}\nMessage: {state.message}"}
        ],
        temperature=0.3,
    )

    latency = (time.time() - start) * 1000
    result_text = response.choices[0].message.content
    tokens = response.usage.total_tokens if response.usage else 0

    try:
        result = json.loads(result_text)
    except json.JSONDecodeError:
        result = {"response": result_text, "reasoning": "Raw response — JSON parse failed"}

    state.ai_response = result.get("response", result_text)
    state.ai_reasoning = result.get("reasoning", "")

    log_decision(
        ticket_id=state.ticket_id,
        node="draft_response",
        input_data=f"category={state.category}, risk={state.risk_level}",
        output_data=json.dumps(result),
        latency_ms=latency,
        tokens_used=tokens,
    )

    return state


def node_route(state: AgentState) -> AgentState:
    """Node 4: Route decision — auto-send or HITL queue based on escalation rules."""
    escalation = state.tool_results.get("escalation", {})
    state.route_decision = escalation.get("recommended_action", "auto_send")
    state.route_reasons = escalation.get("reasons", [])

    log_decision(
        ticket_id=state.ticket_id,
        node="route",
        input_data=f"category={state.category}, risk={state.risk_level}",
        output_data=json.dumps({"decision": state.route_decision, "reasons": state.route_reasons}),
        latency_ms=0,
        tokens_used=0,
    )

    return state


def run_agent(ticket_id: int, parent_id: str, subject: str, message: str) -> AgentState:
    """
    Execute the full agent graph: classify → enrich → draft → route.
    Returns final state with all decisions made.

    INTERVIEW NOTE:
    - This is the "graph execution" — each node transforms state sequentially
    - In LangGraph terms: this is a LinearGraph with a conditional edge at route
    - Production enhancement: add retry logic, timeout per node, circuit breaker
    """
    state = AgentState(
        ticket_id=ticket_id,
        parent_id=parent_id,
        subject=subject,
        message=message,
    )

    # Execute graph nodes in sequence
    state = node_classify(state)
    state = node_enrich(state)
    state = node_draft_response(state)
    state = node_route(state)

    return state
