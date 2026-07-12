"""
INTERVIEW NOTE:
- Tools = cách agent tương tác với external systems (DB, APIs, business rules)
- Mỗi tool có docstring rõ ràng → LLM đọc docstring để biết khi nào gọi tool nào
- Production: tools connect to real CRM, real DB. Demo: dùng in-memory data
- KEY CONCEPT: Agent DECIDES which tools to call based on context — không hardcode sequence
"""

from seed_data import FAQ_DATABASE, PARENT_PROFILES, ESCALATION_RULES


def search_faq(query: str) -> dict:
    """Search the FAQ knowledge base for relevant answers.
    Use when parent asks a common question about features, billing, or how-to."""
    query_lower = query.lower()
    results = []
    for faq in FAQ_DATABASE:
        if any(word in faq["question"].lower() for word in query_lower.split()):
            results.append(faq)
    if not results:
        return {"found": False, "message": "No relevant FAQ found"}
    return {"found": True, "results": results[:3]}


def get_parent_profile(parent_id: str) -> dict:
    """Get parent's profile including subscription tier, tenure, and churn risk.
    Use to assess customer value and personalize response tone."""
    profile = PARENT_PROFILES.get(parent_id)
    if not profile:
        return {"found": False, "message": f"No profile found for {parent_id}"}
    return {"found": True, "profile": profile}


def check_escalation_rules(category: str, risk_level: str, parent_id: str) -> dict:
    """Check business rules to determine if ticket needs human review.
    Returns whether to escalate and the reason why."""
    rules = ESCALATION_RULES.get(category, {})
    profile = PARENT_PROFILES.get(parent_id, {})

    should_escalate = False
    reasons = []

    if rules.get("auto_escalate"):
        should_escalate = True
        reasons.append(rules["reason"])

    if risk_level == "high":
        should_escalate = True
        reasons.append("High risk level detected")

    if profile.get("tier") == "premium" and profile.get("churn_risk") == "high":
        should_escalate = True
        reasons.append("Premium user with high churn risk — needs careful handling")

    if category == "complaint" and risk_level in ("medium", "high"):
        should_escalate = True
        reasons.append(rules.get("reason", "Complaint needs review"))

    return {
        "should_escalate": should_escalate,
        "reasons": reasons if reasons else ["Low risk — safe for auto-response"],
        "recommended_action": "hitl_queue" if should_escalate else "auto_send"
    }


# Tool definitions for OpenAI function calling format
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "search_faq",
            "description": "Search the FAQ knowledge base for relevant answers. Use when parent asks a common question.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query based on the parent's question"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_parent_profile",
            "description": "Get parent's profile including subscription tier, tenure, and churn risk.",
            "parameters": {
                "type": "object",
                "properties": {
                    "parent_id": {"type": "string", "description": "The parent's ID"}
                },
                "required": ["parent_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "check_escalation_rules",
            "description": "Check business rules to determine if this ticket needs human review.",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": ["billing", "safety", "scheduling", "complaint", "general"]},
                    "risk_level": {"type": "string", "enum": ["low", "medium", "high"]},
                    "parent_id": {"type": "string"}
                },
                "required": ["category", "risk_level", "parent_id"]
            }
        }
    }
]

TOOL_MAP = {
    "search_faq": search_faq,
    "get_parent_profile": get_parent_profile,
    "check_escalation_rules": check_escalation_rules,
}
