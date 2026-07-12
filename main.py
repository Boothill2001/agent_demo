"""
TeenCare AI Support Agent — Demo System
========================================
Run: python main.py
Then open: http://localhost:8000/dashboard

INTERVIEW NOTE:
- FastAPI chosen for: auto docs (Swagger), async support, Pydantic integration, production-ready
- Endpoints mirror real production: submit ticket → process → queue → approve/reject → metrics
- /docs endpoint = free API documentation for team collaboration
- CORS enabled for frontend dashboard

Q: "Walk me through the system end-to-end?"
A: "1. Parent submits ticket via POST /tickets
    2. Agent graph processes: classify → enrich (tools) → draft → route
    3. Low-risk: auto-resolve, response stored. High-risk: enters HITL queue.
    4. Reviewer opens dashboard, sees pending items with AI draft + reasoning.
    5. Approve: response sent. Reject: feedback stored for prompt improvement.
    6. /metrics shows system health: approval rate, latency, volume."
"""

import json
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware

from models import TicketCreate, Ticket, TicketStatus, init_db, get_db
from agent import run_agent
from hitl import add_to_queue, get_pending_items, approve_item, reject_item
from logger import get_ticket_trace, get_metrics
from feedback import get_rejection_summary, generate_prompt_improvement
from seed_data import SAMPLE_TICKETS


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


# ═══ TICKET ENDPOINTS ═══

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


# ═══ HITL QUEUE ENDPOINTS ═══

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


# ═══ MONITORING ENDPOINTS ═══

@app.get("/metrics")
def metrics():
    """System metrics: approval rate, latency, category distribution."""
    return get_metrics()


@app.get("/logs/{ticket_id}")
def logs(ticket_id: int):
    """Get full agent decision trace for a specific ticket."""
    return get_ticket_trace(ticket_id)


# ═══ FEEDBACK ENDPOINTS ═══

@app.get("/feedback/summary")
def feedback_summary():
    """Get rejection pattern analysis."""
    return get_rejection_summary()


@app.post("/feedback/improve")
def suggest_improvements():
    """Use AI to analyze rejections and suggest prompt improvements."""
    return generate_prompt_improvement()


# ═══ UTILITY ENDPOINTS ═══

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


if __name__ == "__main__":
    import uvicorn
    print("\n" + "="*60)
    print("  TeenCare AI Support Agent — Demo System")
    print("="*60)
    print("  Dashboard:  http://localhost:8000/dashboard")
    print("  API Docs:   http://localhost:8000/docs")
    print("  Seed data:  POST http://localhost:8000/seed")
    print("="*60 + "\n")
    uvicorn.run(app, host="0.0.0.0", port=8000)
