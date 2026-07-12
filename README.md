# TeenCare AI Support Agent — Interview Demo

An AI-powered support ticket system with **Human-in-the-Loop (HITL) review**, built for TeenCare (parenting/edtech platform). Demonstrates end-to-end AI agent workflow: classification → tool calling → response drafting → risk-based routing → human review → feedback loop.

## Screenshots

### HITL Review Dashboard — Metrics & Queue
![Dashboard Overview](screenshots/01_dashboard_overview.png)

### Review Queue — Billing Tickets (Medium Risk)
![Review Queue Billing](screenshots/02_review_queue_billing.png)

### Review Queue — Safety Tickets (High Risk)
![Review Queue Safety](screenshots/03_review_queue_safety.png)

### Reject Flow — Human Provides Feedback
![Reject Flow](screenshots/04_review_queue_reject.png)

### All Tickets — Status Overview
![All Tickets](screenshots/05_all_tickets.png)

### Feedback Loop — Rejection Pattern Analysis
![Feedback](screenshots/06_feedback.png)

## Quick Start

```bash
cd teencare_agent_demo
pip install fastapi uvicorn openai pydantic
python main.py
```

Then:
- Dashboard: http://localhost:8000/dashboard
- API Docs: http://localhost:8000/docs
- Seed data: Click "Seed Sample Tickets" on dashboard (or POST /seed)

## System Architecture

```
Parent Ticket → [CLASSIFY] → [ENRICH tools] → [DRAFT response] → [ROUTE]
                                                                      │
                                                            ┌─────────┴──────────┐
                                                            │                    │
                                                       [AUTO-SEND]         [HITL QUEUE]
                                                            │                    │
                                                       Response sent      Human reviews
                                                                               │
                                                                    ┌─────┴─────┐
                                                                 Approve    Reject
                                                                    │           │
                                                               Send reply  Feedback loop
                                                                           (improve prompts)
```

## Key Files (đọc theo thứ tự)

1. **agent.py** — Core agent graph. Đọc `run_agent()` và 4 nodes.
2. **tools.py** — Agent tools + TOOL_DEFINITIONS (OpenAI function calling format)
3. **hitl.py** — HITL queue: add, approve, reject logic
4. **logger.py** — Structured decision logging + metrics calculation
5. **feedback.py** — Rejection analysis + prompt improvement suggestions
6. **main.py** — FastAPI endpoints tying everything together
7. **seed_data.py** — Sample tickets, parent profiles, escalation rules

## Interview Cheat Sheet

### "Walk me through how a ticket is processed?"
1. Parent submits ticket → POST /tickets
2. Agent CLASSIFIES: LLM determines category + risk level (structured JSON output)
3. Agent ENRICHES: calls tools (FAQ search, parent profile, escalation rules)
4. Agent DRAFTS: LLM generates response using enriched context
5. Agent ROUTES: business rules decide auto-send vs HITL queue
6. If HITL: human sees AI draft + reasoning, approves/edits/rejects
7. Rejection → feedback stored → periodic analysis → prompt improvements

### "Why not just use LangChain/LangGraph directly?"
"In production, I use LangGraph for multi-agent orchestration scenarios. For single-agent
linear workflows, a manual state machine gives me: 1) Full control over error handling per node,
2) No framework upgrade breaking changes, 3) Easy per-node latency profiling, 4) Simpler debugging.
LangGraph's value is in complex multi-agent communication — overkill for linear pipelines."

### "How do you decide what needs human review?"
"Risk-based routing with business rules. Three signals:
1) Category-level rules: ALL safety issues → human (liability)
2) Risk assessment: HIGH risk from any category → human
3) Customer context: Premium users with high churn risk → human
The goal: 80% auto-handled (saves human time), 20% reviewed (prevents damage).
Threshold is configurable and tuned based on approval rate metrics."

### "How do you monitor AI quality?"
"Three layers:
1) Decision logging: every node's input/output/latency tracked (GET /logs/{ticket_id})
2) Aggregate metrics: approval rate, latency P95, category distribution trends
3) Feedback loop: rejection reasons → pattern analysis → prompt improvements
Alert if approval rate drops below 80% or latency exceeds SLA."

### "How does the feedback loop work?"
"Closed-loop system:
1) Human rejects AI response → must provide reason
2) Reasons accumulate → periodic analysis (weekly in prod)
3) AI analyzes rejection patterns → suggests prompt changes
4) Engineer reviews suggestions → updates system prompts
5) A/B test new prompts against historical tickets
Result: continuous improvement without model retraining."

### "What would you do differently in production?"
- SQLite → PostgreSQL (concurrency, durability)
- Add Redis for caching frequently-asked FAQ matches
- Implement rate limiting + circuit breaker for LLM API
- Add Celery/background tasks for async ticket processing
- Structured logging → ship to ELK/Datadog
- Add evaluation pipeline (golden test set of tickets)
- Multi-tenant: separate queues per team (billing team, safety team)
- SLA tracking: alert if HITL item pending > 30 minutes
