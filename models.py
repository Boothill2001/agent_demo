"""
INTERVIEW NOTE:
- Pydantic = validation at system boundaries (API input, LLM output parsing)
- SQLite cho prototype → production swap sang PostgreSQL chỉ đổi connection string
- Tách rõ: domain models (Ticket, AgentState) vs DB operations (init_db, save_*)
- Enum cho category/risk → type safety, IDE autocomplete, fewer bugs
"""

import sqlite3
import json
from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel

from config import DB_PATH


class Category(str, Enum):
    BILLING = "billing"
    SAFETY = "safety"
    SCHEDULING = "scheduling"
    COMPLAINT = "complaint"
    GENERAL = "general"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TicketStatus(str, Enum):
    PENDING = "pending"
    AUTO_RESOLVED = "auto_resolved"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class TicketCreate(BaseModel):
    parent_id: str
    subject: str
    message: str


class Ticket(BaseModel):
    id: Optional[int] = None
    parent_id: str
    subject: str
    message: str
    category: Optional[Category] = None
    risk_level: Optional[RiskLevel] = None
    status: TicketStatus = TicketStatus.PENDING
    ai_response: Optional[str] = None
    final_response: Optional[str] = None
    created_at: str = ""


class AgentDecision(BaseModel):
    ticket_id: int
    node: str  # classify, draft, route, execute
    input_data: str
    output_data: str
    latency_ms: float
    tokens_used: int
    timestamp: str = ""


class HITLItem(BaseModel):
    id: Optional[int] = None
    ticket_id: int
    ai_response: str
    ai_reasoning: str
    status: str = "pending"  # pending, approved, rejected
    reviewer_note: Optional[str] = None
    created_at: str = ""


class FeedbackEntry(BaseModel):
    id: Optional[int] = None
    ticket_id: int
    rejected_response: str
    rejection_reason: str
    category: Category
    created_at: str = ""


def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute("""CREATE TABLE IF NOT EXISTS tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        parent_id TEXT NOT NULL,
        subject TEXT NOT NULL,
        message TEXT NOT NULL,
        category TEXT,
        risk_level TEXT,
        status TEXT DEFAULT 'pending',
        ai_response TEXT,
        final_response TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS agent_decisions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL,
        node TEXT NOT NULL,
        input_data TEXT,
        output_data TEXT,
        latency_ms REAL,
        tokens_used INTEGER,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS hitl_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL,
        ai_response TEXT NOT NULL,
        ai_reasoning TEXT NOT NULL,
        status TEXT DEFAULT 'pending',
        reviewer_note TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL,
        rejected_response TEXT NOT NULL,
        rejection_reason TEXT NOT NULL,
        category TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")

    conn.commit()
    conn.close()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn
