"""
INTERVIEW NOTE:
- HITL = Human-In-The-Loop. Sống còn cho production AI.
- Tại sao không auto-send hết? → AI hallucinate, tone sai, miss context.
  High-risk actions (refunds, safety, legal) PHẢI có human verify.
- Pattern: AI draft → queue → human approve/edit/reject → execute
- Approve: response gửi đi. Reject: response bị cancel + feedback stored.

Q: "Khi nào cần HITL vs khi nào auto?"
A: "Risk-based routing. Tôi define business rules:
   - Safety issues → ALWAYS human (liability)
   - Premium user complaints → human (churn prevention)
   - Simple FAQ questions → auto (80% volume, saves human time)
   Rule of thumb: nếu action sai gây damage > cost of human review → HITL"

Q: "HITL queue design considerations?"
A: "1) Priority ordering (high-risk first), 2) SLA tracking (max wait time),
   3) Assignment logic (route to specialist), 4) Bulk actions for efficiency,
   5) Feedback capture on reject (fuels improvement)"
"""

import sqlite3
from datetime import datetime
from config import DB_PATH


def add_to_queue(ticket_id: int, ai_response: str, ai_reasoning: str) -> int:
    """Add a ticket to the HITL review queue."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        """INSERT INTO hitl_queue (ticket_id, ai_response, ai_reasoning, status, created_at)
           VALUES (?, ?, ?, 'pending', ?)""",
        (ticket_id, ai_response, ai_reasoning, datetime.now().isoformat())
    )
    item_id = c.lastrowid
    conn.commit()
    conn.close()
    return item_id


def get_pending_items() -> list[dict]:
    """Get all pending HITL items for the review dashboard."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("""
        SELECT h.*, t.parent_id, t.subject, t.message, t.category, t.risk_level
        FROM hitl_queue h
        JOIN tickets t ON h.ticket_id = t.id
        WHERE h.status = 'pending'
        ORDER BY t.risk_level DESC, h.created_at ASC
    """)
    rows = c.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def approve_item(item_id: int, reviewer_note: str = "") -> dict:
    """Approve an AI response — it will be sent to the parent."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute("UPDATE hitl_queue SET status = 'approved', reviewer_note = ? WHERE id = ?",
              (reviewer_note, item_id))

    c.execute("SELECT ticket_id, ai_response FROM hitl_queue WHERE id = ?", (item_id,))
    row = c.fetchone()
    if row:
        ticket_id, ai_response = row
        final = reviewer_note if reviewer_note else ai_response
        c.execute("UPDATE tickets SET status = 'approved', final_response = ? WHERE id = ?",
                  (final, ticket_id))

    conn.commit()
    conn.close()
    return {"status": "approved", "item_id": item_id, "ticket_id": ticket_id}


def reject_item(item_id: int, rejection_reason: str) -> dict:
    """Reject an AI response — logs feedback for improvement."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute("UPDATE hitl_queue SET status = 'rejected', reviewer_note = ? WHERE id = ?",
              (rejection_reason, item_id))

    c.execute("SELECT ticket_id, ai_response FROM hitl_queue WHERE id = ?", (item_id,))
    row = c.fetchone()
    if row:
        ticket_id, ai_response = row
        c.execute("UPDATE tickets SET status = 'rejected' WHERE id = ?", (ticket_id,))
        # Store feedback for prompt improvement
        c.execute(
            """INSERT INTO feedback (ticket_id, rejected_response, rejection_reason, category, created_at)
               SELECT ?, ?, ?, t.category, ?
               FROM tickets t WHERE t.id = ?""",
            (ticket_id, ai_response, rejection_reason, datetime.now().isoformat(), ticket_id)
        )

    conn.commit()
    conn.close()
    return {"status": "rejected", "item_id": item_id, "ticket_id": ticket_id}
