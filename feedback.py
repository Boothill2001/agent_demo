"""
INTERVIEW NOTE:
- Feedback loop = cách AI systems improve over time WITHOUT retraining
- Flow: human reject → store reason → analyze patterns → improve prompts
- Đây là "prompt engineering as a process", không phải one-shot
- Production: weekly review of rejections → update system prompts → A/B test

Q: "Làm sao improve AI quality over time?"
A: "3 mechanisms:
   1) Feedback loop: rejection reasons → identify weak spots → fix prompts
   2) Evaluation pipeline: run new prompts against historical tickets → compare
   3) Approval rate tracking: alert if drops below threshold (80%+)
   Không cần retrain model — prompt improvements đủ cho most cases."

Q: "Khi nào cần retrain vs khi nào chỉ improve prompts?"
A: "Prompts first (fast, cheap). Retrain khi: 1) New domain knowledge needed,
   2) Prompt too long (token cost), 3) Consistency issues across similar inputs.
   Fine-tuning is expensive — exhaust prompt engineering first."
"""

import sqlite3
from datetime import datetime
from config import DB_PATH, client, MODEL


def get_rejection_summary() -> dict:
    """Analyze rejection patterns to identify prompt improvement opportunities."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    c.execute("""
        SELECT category, rejection_reason, rejected_response, ticket_id
        FROM feedback
        ORDER BY created_at DESC
        LIMIT 50
    """)
    rejections = [dict(r) for r in c.fetchall()]
    conn.close()

    if not rejections:
        return {"total_rejections": 0, "patterns": [], "suggestion": "No rejections yet — system performing well"}

    # Group by category
    by_category = {}
    for r in rejections:
        cat = r["category"] or "unknown"
        if cat not in by_category:
            by_category[cat] = []
        by_category[cat].append(r["rejection_reason"])

    return {
        "total_rejections": len(rejections),
        "by_category": {k: len(v) for k, v in by_category.items()},
        "recent_reasons": [r["rejection_reason"] for r in rejections[:10]],
    }


def generate_prompt_improvement(category: str = None) -> dict:
    """Use LLM to analyze rejections and suggest prompt improvements.

    INTERVIEW NOTE: This is meta-AI — using AI to improve AI prompts.
    In production, this runs weekly and outputs suggestions for human review.
    """
    summary = get_rejection_summary()
    if summary["total_rejections"] == 0:
        return {"suggestion": "No rejections to analyze yet"}

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    query = "SELECT rejection_reason, rejected_response, category FROM feedback ORDER BY created_at DESC LIMIT 10"
    c.execute(query)
    recent = [dict(r) for r in c.fetchall()]
    conn.close()

    prompt = f"""Analyze these rejected AI responses and suggest prompt improvements.

Rejections:
{chr(10).join([f"- Category: {r['category']}, Reason: {r['rejection_reason']}, Response snippet: {r['rejected_response'][:100]}" for r in recent])}

Based on these patterns, suggest:
1. What the AI is doing wrong
2. Specific prompt additions/changes to fix it
3. Any new business rules to add

Respond in JSON: {{"analysis": "...", "prompt_changes": ["..."], "new_rules": ["..."]}}"""

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": "You are a prompt engineering expert analyzing AI system failures."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.2,
        )
        import json
        result = json.loads(response.choices[0].message.content)
    except Exception as e:
        result = {"analysis": f"Error generating suggestions: {str(e)}", "prompt_changes": [], "new_rules": []}

    return result
