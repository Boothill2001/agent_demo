"""
TeenCare AI Support Agent â€” Demo System
========================================
Run: python main.py
Then open: http://localhost:8888/dashboard

INTERVIEW NOTE:
- FastAPI chosen for: auto docs (Swagger), async support, Pydantic integration, production-ready
- Endpoints mirror real production: submit ticket â†’ process â†’ queue â†’ approve/reject â†’ metrics
- /docs endpoint = free API documentation for team collaboration
- CORS enabled for frontend dashboard

Q: "Walk me through the system end-to-end?"
A: "1. Parent submits ticket via POST /tickets
    2. Agent graph processes: classify â†’ enrich (tools) â†’ draft â†’ route
    3. Low-risk: auto-resolve, response stored. High-risk: enters HITL queue.
    4. Reviewer opens dashboard, sees pending items with AI draft + reasoning.
    5. Approve: response sent. Reject: feedback stored for prompt improvement.
    6. /metrics shows system health: approval rate, latency, volume."
"""

import json
import time
import math
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from models import TicketCreate, Ticket, TicketStatus, init_db, get_db
from agent import run_agent, AgentState, node_classify, node_enrich, node_draft_response, node_route
from hitl import add_to_queue, get_pending_items, approve_item, reject_item
from logger import get_ticket_trace, get_metrics
from feedback import get_rejection_summary, generate_prompt_improvement
from seed_data import SAMPLE_TICKETS, PARENT_PROFILES, FAQ_DATABASE, ESCALATION_RULES
from config import client, MODEL
from tools import TOOL_DEFINITIONS, TOOL_MAP


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="TeenCare AI Support Agent",
    description="AI-powered support ticket handling with HITL review",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# â•â•â• TICKET ENDPOINTS â•â•â•

@app.post("/tickets", response_model=dict)
def submit_ticket(ticket: TicketCreate):
    """Submit a new support ticket. Agent processes it immediately."""
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "INSERT INTO tickets (parent_id, subject, message, status) VALUES (?, ?, ?, ?)",
        (ticket.parent_id, ticket.subject, ticket.message, TicketStatus.PENDING)
    )
    ticket_id = c.lastrowid
    conn.commit()
    conn.close()

    # Run agent graph
    state = run_agent(ticket_id, ticket.parent_id, ticket.subject, ticket.message)

    # Execute based on route decision
    conn = get_db()
    c = conn.cursor()

    if state.route_decision == "hitl_queue":
        c.execute(
            "UPDATE tickets SET category=?, risk_level=?, status=?, ai_response=? WHERE id=?",
            (state.category, state.risk_level, TicketStatus.IN_REVIEW, state.ai_response, ticket_id)
        )
        conn.commit()
        conn.close()
        add_to_queue(ticket_id, state.ai_response, state.ai_reasoning or "")
        return {
            "ticket_id": ticket_id,
            "status": "in_review",
            "category": state.category,
            "risk_level": state.risk_level,
            "message": "Ticket routed to human review queue",
            "ai_draft": state.ai_response,
            "route_reasons": state.route_reasons,
        }
    else:
        c.execute(
            "UPDATE tickets SET category=?, risk_level=?, status=?, ai_response=?, final_response=? WHERE id=?",
            (state.category, state.risk_level, TicketStatus.AUTO_RESOLVED, state.ai_response, state.ai_response, ticket_id)
        )
        conn.commit()
        conn.close()
        return {
            "ticket_id": ticket_id,
            "status": "auto_resolved",
            "category": state.category,
            "risk_level": state.risk_level,
            "response": state.ai_response,
            "route_reasons": state.route_reasons,
        }


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int):
    """Get ticket details including agent decisions trace."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
    row = c.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Ticket not found")
    ticket = dict(row)
    ticket["trace"] = get_ticket_trace(ticket_id)
    return ticket


@app.get("/tickets")
def list_tickets(limit: int = 20):
    """List recent tickets."""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM tickets ORDER BY created_at DESC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return [dict(r) for r in rows]


# â•â•â• HITL QUEUE ENDPOINTS â•â•â•

@app.get("/queue")
def get_queue():
    """Get pending HITL review items."""
    return get_pending_items()


@app.post("/queue/{item_id}/approve")
def approve(item_id: int, body: dict = None):
    """Approve an AI response. Optionally provide edited response."""
    note = (body or {}).get("reviewer_note", "")
    return approve_item(item_id, note)


@app.post("/queue/{item_id}/reject")
def reject(item_id: int, body: dict = None):
    """Reject an AI response with reason (feeds into feedback loop)."""
    if not body or not body.get("reason"):
        raise HTTPException(status_code=400, detail="Rejection reason required")
    return reject_item(item_id, body["reason"])


# â•â•â• MONITORING ENDPOINTS â•â•â•

@app.get("/metrics")
def metrics():
    """System metrics: approval rate, latency, category distribution."""
    return get_metrics()


@app.get("/logs/{ticket_id}")
def logs(ticket_id: int):
    """Get full agent decision trace for a specific ticket."""
    return get_ticket_trace(ticket_id)


# â•â•â• FEEDBACK ENDPOINTS â•â•â•

@app.get("/feedback/summary")
def feedback_summary():
    """Get rejection pattern analysis."""
    return get_rejection_summary()


@app.post("/feedback/improve")
def suggest_improvements():
    """Use AI to analyze rejections and suggest prompt improvements."""
    return generate_prompt_improvement()


# â•â•â• DEMO ENDPOINTS â€” Debug visibility into pipeline â•â•â•

class DebugTicketRequest(BaseModel):
    parent_id: str
    subject: str
    message: str

@app.post("/demo/trace")
def demo_trace(req: DebugTicketRequest):
    """Process a ticket and return full pipeline trace with every decision."""
    steps = []

    # Step 1: Classify
    classify_prompt = f"""You are a ticket classifier for TeenCare, a parenting/edtech platform.
Classify the support ticket into:
- category: one of [billing, safety, scheduling, complaint, general]
- risk_level: one of [low, medium, high]

Risk assessment rules:
- HIGH: child safety issues, legal threats, data privacy concerns, angry premium users
- MEDIUM: refund requests, complaints, technical issues affecting many users
- LOW: simple questions, scheduling changes, positive feedback

Respond in JSON format: {{"category": "...", "risk_level": "...", "reasoning": "..."}}"""

    start = time.time()
    resp = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": classify_prompt},
            {"role": "user", "content": f"Subject: {req.subject}\nMessage: {req.message}"}
        ],
        temperature=0,
    )
    latency1 = (time.time() - start) * 1000
    raw1 = resp.choices[0].message.content
    tokens1 = resp.usage.total_tokens if resp.usage else 0
    try:
        classification = json.loads(raw1)
    except json.JSONDecodeError:
        classification = {"category": "general", "risk_level": "medium", "reasoning": "Parse failed"}

    steps.append({
        "node": "classify",
        "title": "1. CLASSIFY â€” LLM determines category + risk",
        "input": {"subject": req.subject, "message": req.message},
        "prompt_sent": classify_prompt,
        "llm_raw_response": raw1,
        "parsed_output": classification,
        "latency_ms": round(latency1),
        "tokens_used": tokens1,
    })

    # Step 2: Enrich (tools)
    start = time.time()
    faq_result = TOOL_MAP["search_faq"](req.subject + " " + req.message[:50])
    profile_result = TOOL_MAP["get_parent_profile"](req.parent_id)
    escalation_result = TOOL_MAP["check_escalation_rules"](
        classification.get("category", "general"),
        classification.get("risk_level", "medium"),
        req.parent_id
    )
    latency2 = (time.time() - start) * 1000

    steps.append({
        "node": "enrich",
        "title": "2. ENRICH â€” Call tools to gather context",
        "input": {"parent_id": req.parent_id, "category": classification.get("category"), "risk": classification.get("risk_level")},
        "tool_calls": [
            {"function": "search_faq", "params": {"query": req.subject}, "result": faq_result},
            {"function": "get_parent_profile", "params": {"parent_id": req.parent_id}, "result": profile_result},
            {"function": "check_escalation_rules", "params": {"category": classification.get("category"), "risk": classification.get("risk_level")}, "result": escalation_result},
        ],
        "latency_ms": round(latency2),
        "tokens_used": 0,
    })

    # Step 3: Draft
    faq_context = ""
    if faq_result.get("found"):
        faq_context = "\n".join([f"- {f['question']}: {f['answer']}" for f in faq_result["results"]])
    profile = profile_result.get("profile", {})
    profile_ctx = f"Customer: {profile.get('name', 'Unknown')}, Tier: {profile.get('tier', 'basic')}, Tenure: {profile.get('tenure_months', 0)} months"

    draft_prompt = f"""You are a support agent for TeenCare (parenting/edtech platform).
Draft a helpful, empathetic response to this parent's ticket.

Context:
- Ticket category: {classification.get('category')}
- Risk level: {classification.get('risk_level')}
- {profile_ctx}
- Relevant FAQ info: {faq_context if faq_context else 'None found'}

Guidelines:
- Be warm and professional
- If FAQ has the answer, use it but personalize
- For high-risk: acknowledge urgency, promise escalation to specialist
- For premium users: mention their valued membership
- Keep response concise (2-4 sentences max)

Also provide your reasoning for the response approach in 1 sentence.

Respond in JSON: {{"response": "...", "reasoning": "..."}}"""

    start = time.time()
    resp2 = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": draft_prompt},
            {"role": "user", "content": f"Subject: {req.subject}\nMessage: {req.message}"}
        ],
        temperature=0.3,
    )
    latency3 = (time.time() - start) * 1000
    raw3 = resp2.choices[0].message.content
    tokens3 = resp2.usage.total_tokens if resp2.usage else 0
    try:
        draft = json.loads(raw3)
    except json.JSONDecodeError:
        draft = {"response": raw3, "reasoning": "Parse failed"}

    steps.append({
        "node": "draft",
        "title": "3. DRAFT â€” LLM generates response with enriched context",
        "input": {"category": classification.get("category"), "faq_found": faq_result.get("found", False), "profile": profile_ctx},
        "prompt_sent": draft_prompt,
        "llm_raw_response": raw3,
        "parsed_output": draft,
        "latency_ms": round(latency3),
        "tokens_used": tokens3,
    })

    # Step 4: Route
    should_escalate = escalation_result.get("should_escalate", False)
    route_decision = "hitl_queue" if should_escalate else "auto_send"
    route_reasons = escalation_result.get("reasons", [])

    steps.append({
        "node": "route",
        "title": "4. ROUTE â€” Business rules decide auto-send vs HITL",
        "input": {"category": classification.get("category"), "risk": classification.get("risk_level"), "escalation_check": escalation_result},
        "logic": f"should_escalate={should_escalate} â†’ {route_decision}",
        "decision": route_decision,
        "reasons": route_reasons,
        "latency_ms": 0,
        "tokens_used": 0,
    })

    # Step 5: Execute
    steps.append({
        "node": "execute",
        "title": f"5. EXECUTE â€” {'Queue for human review' if route_decision == 'hitl_queue' else 'Auto-send response'}",
        "action": route_decision,
        "response": draft.get("response", ""),
        "latency_ms": 0,
    })

    total_latency = sum(s.get("latency_ms", 0) for s in steps)
    total_tokens = sum(s.get("tokens_used", 0) for s in steps)

    return {
        "steps": steps,
        "summary": {
            "category": classification.get("category"),
            "risk_level": classification.get("risk_level"),
            "route": route_decision,
            "total_latency_ms": round(total_latency),
            "total_tokens": total_tokens,
            "response_preview": draft.get("response", "")[:100],
        }
    }


@app.post("/demo/function-calling")
def demo_function_calling(req: DebugTicketRequest):
    """Demo real OpenAI function calling â€” LLM decides which tools to call."""
    messages_log = []

    system_msg = f"""You are a TeenCare support agent. Analyze this ticket and use the available tools to:
1. Search FAQ for relevant answers
2. Get the parent's profile (parent_id: {req.parent_id})
3. Check escalation rules based on your assessment

After gathering information, provide a helpful response.
Classify the ticket first: category (billing/safety/scheduling/complaint/general) and risk (low/medium/high)."""

    msgs = [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": f"Subject: {req.subject}\nMessage: {req.message}"}
    ]
    messages_log.append({"step": 1, "role": "user", "content": f"Subject: {req.subject}\nMessage: {req.message}", "note": f"Sent with {len(TOOL_DEFINITIONS)} tool definitions"})

    start = time.time()
    response = client.chat.completions.create(model=MODEL, messages=msgs, tools=TOOL_DEFINITIONS, tool_choice="auto")
    latency1 = (time.time() - start) * 1000

    msg = response.choices[0].message
    tool_calls_data = []

    if msg.tool_calls:
        messages_log.append({"step": 2, "role": "assistant", "content": f"LLM requested {len(msg.tool_calls)} tool call(s)", "tool_calls": [{"name": tc.function.name, "args": json.loads(tc.function.arguments)} for tc in msg.tool_calls], "latency_ms": round(latency1)})
        msgs.append(msg)

        for tc in msg.tool_calls:
            func_name = tc.function.name
            func_args = json.loads(tc.function.arguments)
            result = TOOL_MAP[func_name](**func_args) if func_name in TOOL_MAP else {"error": "Unknown function"}
            tool_calls_data.append({"function": func_name, "arguments": func_args, "result": result, "call_id": tc.id})
            msgs.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(result)})
            messages_log.append({"step": 3, "role": "tool", "content": json.dumps(result, default=str)[:200], "function": func_name})

        start = time.time()
        final = client.chat.completions.create(model=MODEL, messages=msgs)
        latency2 = (time.time() - start) * 1000
        final_text = final.choices[0].message.content
        messages_log.append({"step": 4, "role": "assistant", "content": final_text, "latency_ms": round(latency2)})
    else:
        final_text = msg.content or ""
        latency2 = 0
        messages_log.append({"step": 2, "role": "assistant", "content": final_text, "note": "No tools called", "latency_ms": round(latency1)})

    return {
        "messages": messages_log,
        "tool_calls": tool_calls_data,
        "final_response": final_text,
        "total_latency_ms": round(latency1 + latency2),
    }


RAG_KNOWLEDGE_BASE = [
    {"id": "doc_1", "title": "Subscription Plans", "content": "TeenCare offers three plans: Basic ($9.99/month) includes screen time monitoring and weekly reports. Premium ($19.99/month) adds AI tutoring, unlimited sessions, and priority support. Family ($29.99/month) covers up to 3 children with all Premium features plus family dashboard."},
    {"id": "doc_2", "title": "Cancellation & Refund Policy", "content": "To cancel your subscription, go to Settings > Subscription > Cancel. You retain access until the end of your billing period. Full refund available within 7 days of purchase. After 7 days, prorated refund for unused months. Contact billing@teencare.com for refund requests."},
    {"id": "doc_3", "title": "Screen Time Reports", "content": "Weekly screen time reports are generated every Sunday at 8pm. Access them via Dashboard > Reports > Weekly Screen Time. Reports include: total usage hours, app breakdown, daily patterns, and comparison with recommended limits by age group."},
    {"id": "doc_4", "title": "Child Safety Features", "content": "TeenCare includes content filtering, chat monitoring, and inappropriate content detection. All safety incidents are reviewed by our Trust & Safety team within 2 hours. Parents can report concerns via Safety > Report Incident. Emergency contacts are available 24/7."},
    {"id": "doc_5", "title": "AI Tutoring Sessions", "content": "Premium members get unlimited AI-powered tutoring sessions. Sessions adapt to your child's learning pace and style. Progress tracking shows improvement areas and achievements. Tutors specialize in Math, Science, English, and Vietnamese. Schedule sessions via Schedule > Book Tutor."},
    {"id": "doc_6", "title": "Data Privacy & Security", "content": "TeenCare uses end-to-end encryption for all communications. We never sell personal data. Anonymized, aggregated data may be used to improve our AI models. Parents can request complete data deletion at any time via Settings > Privacy > Delete My Data. We comply with COPPA and GDPR regulations."},
    {"id": "doc_7", "title": "Troubleshooting App Issues", "content": "If the app crashes: 1) Clear app cache in device settings. 2) Update to the latest version from App Store or Google Play. 3) Restart your device. 4) If the issue persists, email tech@teencare.com with your device model and OS version. Known issue: Android 14 users may experience dashboard loading delays."},
    {"id": "doc_8", "title": "Scheduling & Rescheduling", "content": "Book tutoring sessions via Schedule > My Sessions > Book New. Reschedule or cancel sessions at least 24 hours in advance. Late cancellations count as used sessions. Recurring schedules can be set up for weekly consistency. Time zones are automatically detected."},
]

def _embed_text(text):
    words = text.lower().split()
    dim = 128
    vector = [0.0] * dim
    for word in words:
        for i, ch in enumerate(word):
            idx = (ord(ch) * 7 + i * 13) % dim
            vector[idx] += 1.0
        for i in range(len(word) - 1):
            bigram = word[i:i+2]
            idx = (ord(bigram[0]) * 31 + ord(bigram[1]) * 37) % dim
            vector[idx] += 0.5
    norm = math.sqrt(sum(x*x for x in vector)) or 1.0
    return [x / norm for x in vector]

def _cosine_sim(a, b):
    dot = sum(x*y for x, y in zip(a, b))
    na = math.sqrt(sum(x*x for x in a))
    nb = math.sqrt(sum(x*x for x in b))
    return dot / (na * nb) if na and nb else 0.0

@app.post("/demo/rag")
def demo_rag(body: dict):
    """RAG pipeline demo â€” embed query, search, augment, generate."""
    query = body.get("query", "How do I cancel my subscription?")
    steps = []

    # Step 1: Embed docs
    doc_embeddings = []
    for doc in RAG_KNOWLEDGE_BASE:
        emb = _embed_text(doc["content"])
        doc_embeddings.append({"id": doc["id"], "title": doc["title"], "content": doc["content"], "embedding_preview": emb[:5]})

    steps.append({"step": "embed_documents", "title": "1. Embed all documents into vectors", "count": len(RAG_KNOWLEDGE_BASE), "dimensions": len(_embed_text("test")), "documents": [{"title": d["title"], "chars": len(d["content"])} for d in RAG_KNOWLEDGE_BASE]})

    # Step 2: Embed query
    query_emb = _embed_text(query)
    steps.append({"step": "embed_query", "title": "2. Embed the query", "query": query, "embedding_preview": [round(x, 4) for x in query_emb[:8]]})

    # Step 3: Search
    scores = []
    for i, doc in enumerate(RAG_KNOWLEDGE_BASE):
        doc_emb = _embed_text(doc["content"])
        sim = _cosine_sim(query_emb, doc_emb)
        scores.append({"rank": 0, "title": doc["title"], "similarity": round(sim, 4), "content": doc["content"]})
    scores.sort(key=lambda x: x["similarity"], reverse=True)
    for i, s in enumerate(scores):
        s["rank"] = i + 1
    top_k = scores[:3]

    steps.append({"step": "vector_search", "title": "3. Find most similar documents (cosine similarity)", "all_scores": scores, "top_k": top_k})

    # Step 4: Augment prompt
    context = "\n\n".join([f"[{r['title']}]: {r['content']}" for r in top_k])
    augmented = f"Answer using ONLY this context:\n\n{context}\n\nQuestion: {query}"
    steps.append({"step": "augment", "title": "4. Inject retrieved docs into prompt", "context_length": len(context), "num_docs": len(top_k), "augmented_prompt": augmented})

    # Step 5: Generate
    start = time.time()
    resp = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": "You are a helpful TeenCare support assistant. Answer based only on provided context."},
            {"role": "user", "content": augmented}
        ],
        temperature=0.2,
    )
    latency = (time.time() - start) * 1000
    answer = resp.choices[0].message.content
    tokens = resp.usage.total_tokens if resp.usage else 0
    steps.append({"step": "generate", "title": "5. LLM generates answer using context", "answer": answer, "latency_ms": round(latency), "tokens": tokens})

    return {"query": query, "steps": steps, "answer": answer}


@app.get("/demo/sample-tickets")
def get_sample_tickets():
    """Get sample tickets for the debug demo."""
    return SAMPLE_TICKETS




# === CHAT STREAMING ENDPOINT ===

def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.post("/chat/stream")
async def chat_stream(ticket: TicketCreate):
    async def generate():
        state = AgentState(
            ticket_id=0,
            parent_id=ticket.parent_id,
            subject=ticket.subject,
            message=ticket.message,
        )

        conn = get_db()
        c = conn.cursor()
        c.execute(
            "INSERT INTO tickets (parent_id, subject, message, status) VALUES (?, ?, ?, ?)",
            (ticket.parent_id, ticket.subject, ticket.message, TicketStatus.PENDING),
        )
        state.ticket_id = c.lastrowid
        conn.commit()
        conn.close()

        yield _sse("step_start", {"node": "classify", "label": "Classifying ticket..."})
        t0 = time.time()
        state = await asyncio.to_thread(node_classify, state)
        lat = round((time.time() - t0) * 1000)
        yield _sse("step_complete", {
            "node": "classify", "latency_ms": lat,
            "result": {"category": state.category, "risk_level": state.risk_level},
        })

        yield _sse("step_start", {"node": "enrich", "label": "Gathering context..."})
        t0 = time.time()

        faq_result = await asyncio.to_thread(
            TOOL_MAP["search_faq"], state.subject + " " + state.message[:50]
        )
        yield _sse("tool_call", {
            "tool": "search_faq", "label": "Searching FAQ...",
            "result": faq_result,
        })

        profile_result = await asyncio.to_thread(
            TOOL_MAP["get_parent_profile"], state.parent_id
        )
        yield _sse("tool_call", {
            "tool": "get_parent_profile", "label": "Looking up parent profile...",
            "result": profile_result,
        })

        escalation_result = await asyncio.to_thread(
            TOOL_MAP["check_escalation_rules"],
            state.category, state.risk_level, state.parent_id,
        )
        yield _sse("tool_call", {
            "tool": "check_escalation_rules", "label": "Checking escalation rules...",
            "result": escalation_result,
        })

        state.tool_results = {
            "faq": faq_result,
            "profile": profile_result,
            "escalation": escalation_result,
        }
        lat = round((time.time() - t0) * 1000)
        yield _sse("step_complete", {"node": "enrich", "latency_ms": lat})

        yield _sse("step_start", {"node": "draft", "label": "Drafting response..."})
        t0 = time.time()

        faq_context = ""
        if state.tool_results.get("faq", {}).get("found"):
            faqs = state.tool_results["faq"]["results"]
            faq_context = "\n".join([f"- {f['question']}: {f['answer']}" for f in faqs])
        profile = state.tool_results.get("profile", {}).get("profile", {})
        profile_ctx = (
            f"Customer: {profile.get('name', 'Unknown')}, "
            f"Tier: {profile.get('tier', 'basic')}, "
            f"Tenure: {profile.get('tenure_months', 0)} months"
        )

        draft_prompt = f"""You are a support agent for TeenCare (parenting/edtech platform).
Draft a helpful, empathetic response to this parent's ticket.

Context:
- Ticket category: {state.category}
- Risk level: {state.risk_level}
- {profile_ctx}
- Relevant FAQ info: {faq_context if faq_context else 'None found'}

Guidelines:
- Be warm and professional
- If FAQ has the answer, use it but personalize
- For high-risk: acknowledge urgency, promise escalation to specialist
- For premium users: mention their valued membership
- Keep response concise (2-4 sentences max)

Respond with ONLY the response text, no JSON wrapping."""

        try:
            stream = client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": draft_prompt},
                    {"role": "user", "content": f"Subject: {state.subject}\nMessage: {state.message}"},
                ],
                temperature=0.3,
                stream=True,
            )
            full_response = ""
            for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices[0].delta else None
                if delta:
                    full_response += delta
                    yield _sse("response_token", {"token": delta})
            state.ai_response = full_response
        except Exception:
            state = await asyncio.to_thread(node_draft_response, state)
            yield _sse("response_token", {"token": state.ai_response})

        lat = round((time.time() - t0) * 1000)
        tokens_est = len((state.ai_response or "").split()) * 2
        yield _sse("step_complete", {
            "node": "draft", "latency_ms": lat, "tokens_est": tokens_est,
        })

        yield _sse("step_start", {"node": "route", "label": "Routing decision..."})
        state = node_route(state)
        yield _sse("step_complete", {
            "node": "route", "latency_ms": 0,
            "result": {"decision": state.route_decision, "reasons": state.route_reasons},
        })

        conn = get_db()
        c = conn.cursor()
        if state.route_decision == "hitl_queue":
            c.execute(
                "UPDATE tickets SET category=?, risk_level=?, status=?, ai_response=? WHERE id=?",
                (state.category, state.risk_level, TicketStatus.IN_REVIEW, state.ai_response, state.ticket_id),
            )
            conn.commit()
            conn.close()
            add_to_queue(state.ticket_id, state.ai_response, state.ai_reasoning or "")
        else:
            c.execute(
                "UPDATE tickets SET category=?, risk_level=?, status=?, ai_response=?, final_response=? WHERE id=?",
                (state.category, state.risk_level, TicketStatus.AUTO_RESOLVED, state.ai_response, state.ai_response, state.ticket_id),
            )
            conn.commit()
            conn.close()

        yield _sse("done", {
            "ticket_id": state.ticket_id,
            "category": state.category,
            "risk_level": state.risk_level,
            "route": state.route_decision,
            "route_reasons": state.route_reasons,
            "response": state.ai_response,
        })

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.get("/chat", response_class=HTMLResponse)
def chat_page():
    import os
    html_path = os.path.join(os.path.dirname(__file__), "chatbot.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


# === UTILITY ENDPOINTS ===

@app.post("/seed")
def seed_tickets():
    """Load sample tickets for demo purposes."""
    results = []
    for t in SAMPLE_TICKETS:
        ticket = TicketCreate(**t)
        result = submit_ticket(ticket)
        results.append(result)
    return {"seeded": len(results), "results": results}


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard():
    """Serve the HITL review dashboard."""
    import os
    html_path = os.path.join(os.path.dirname(__file__), "dashboard.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/trace-explained", response_class=HTMLResponse)
def trace_explained():
    """Pipeline trace explanation page."""
    import os
    html_path = os.path.join(os.path.dirname(__file__), "trace-explained.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


if __name__ == "__main__":
    import uvicorn
    print("\n" + "="*60)
    print("  TeenCare AI Support Agent â€” Demo System")
    print("="*60)
    print("  Chat Demo:  http://localhost:8888/chat")
    print("  Dashboard:  http://localhost:8888/dashboard")
    print("  API Docs:   http://localhost:8888/docs")
    print("  Seed data:  POST http://localhost:8888/seed")
    print("="*60 + "\n")
    uvicorn.run(app, host="0.0.0.0", port=8888)
