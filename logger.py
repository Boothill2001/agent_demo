"""
INTERVIEW NOTE:
- Logging AI systems ≠ logging traditional apps
- Traditional: log errors + request/response. AI: log EVERY DECISION + reasoning
- Why? Vì AI non-deterministic — cùng input có thể cho khác output. Cần trace WHY
- Structured logs → queryable. "Show me all decisions where agent classified as HIGH risk"
- Production: dùng ELK stack hoặc Datadog. Demo: SQLite + structured dict

Q: "Bạn monitor AI systems thế nào?"
A: "3 layers: 1) Decision logging (mỗi node output gì), 2) Quality metrics
   (approval rate, latency P95), 3) Drift detection (category distribution thay đổi?)
   Feedback từ HITL rejections feed back vào prompt improvements."
"""

import json
import sqlite3
from datetime import datetime
from config import DB_PATH


def log_decision(ticket_id: int, node: str, input_data: str, output_data: str,
                 latency_ms: float, tokens_used: int):
    """Log a single agent decision to the database."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        """INSERT INTO agent_decisions (ticket_id, node, input_data, output_data, latency_ms, tokens_used, timestamp)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (ticket_id, node, input_data, output_data, latency_ms, tokens_used, datetime.now().isoformat())
    )
    conn.commit()
    conn.close()


def get_ticket_trace(ticket_id: int) -> list[dict]:
    """Get full decision trace for a ticket — shows agent's reasoning at each step."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute(
        "SELECT * FROM agent_decisions WHERE ticket_id = ? ORDER BY timestamp",
        (ticket_id,)
    )
    rows = c.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_metrics() -> dict:
    """Calculate system-wide metrics for the dashboard."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    # Total tickets processed
    c.execute("SELECT COUNT(*) as total FROM tickets")
    total = c.fetchone()["total"]

    # Status distribution
    c.execute("SELECT status, COUNT(*) as count FROM tickets GROUP BY status")
    status_dist = {row["status"]: row["count"] for row in c.fetchall()}

    # Category distribution
    c.execute("SELECT category, COUNT(*) as count FROM tickets WHERE category IS NOT NULL GROUP BY category")
    category_dist = {row["category"]: row["count"] for row in c.fetchall()}

    # HITL metrics
    c.execute("SELECT status, COUNT(*) as count FROM hitl_queue GROUP BY status")
    hitl_dist = {row["status"]: row["count"] for row in c.fetchall()}

    approved = hitl_dist.get("approved", 0)
    rejected = hitl_dist.get("rejected", 0)
    total_reviewed = approved + rejected
    approval_rate = (approved / total_reviewed * 100) if total_reviewed > 0 else 0

    # Average latency per node
    c.execute("SELECT node, AVG(latency_ms) as avg_latency FROM agent_decisions GROUP BY node")
    latency_by_node = {row["node"]: round(row["avg_latency"], 1) for row in c.fetchall()}

    # Total tokens used
    c.execute("SELECT SUM(tokens_used) as total_tokens FROM agent_decisions")
    total_tokens = c.fetchone()["total_tokens"] or 0

    conn.close()

    return {
        "total_tickets": total,
        "status_distribution": status_dist,
        "category_distribution": category_dist,
        "hitl_approval_rate": round(approval_rate, 1),
        "hitl_reviewed": total_reviewed,
        "hitl_pending": hitl_dist.get("pending", 0),
        "avg_latency_by_node_ms": latency_by_node,
        "total_tokens_used": total_tokens,
    }
