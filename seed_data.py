"""
INTERVIEW NOTE:
- Seed data mô phỏng real-world tickets mà TeenCare nhận
- Mix đủ categories + risk levels để demo routing logic
- Parent profiles giả lập CRM data (subscription tier, history)
- FAQs = knowledge base mà agent search trước khi trả lời
"""

SAMPLE_TICKETS = [
    {
        "parent_id": "P001",
        "subject": "Cancel subscription",
        "message": "I want to cancel my premium subscription immediately. I've been charged twice this month and nobody responds to my emails. This is unacceptable."
    },
    {
        "parent_id": "P002",
        "subject": "My child's screen time report",
        "message": "Hi, can you tell me how to access the weekly screen time report? I can't find it in the app."
    },
    {
        "parent_id": "P003",
        "subject": "URGENT - Inappropriate content",
        "message": "My 8-year-old daughter was shown inappropriate content through your recommended videos. I need this resolved NOW or I'm contacting the authorities."
    },
    {
        "parent_id": "P004",
        "subject": "Change tutor schedule",
        "message": "Can we move our Tuesday 4pm session to Thursday 5pm? My son has soccer practice on Tuesdays now."
    },
    {
        "parent_id": "P005",
        "subject": "Billing question",
        "message": "What's the difference between the Basic and Premium plans? Thinking about upgrading."
    },
    {
        "parent_id": "P006",
        "subject": "Child bullying report",
        "message": "My son told me another kid in his TeenCare group has been sending him threatening messages. He's scared to go online now. Please help."
    },
    {
        "parent_id": "P007",
        "subject": "App crash on Android",
        "message": "The app keeps crashing every time I try to open the progress dashboard. I'm using a Samsung Galaxy S23 with latest Android."
    },
    {
        "parent_id": "P008",
        "subject": "Refund request",
        "message": "I signed up 3 days ago and the service is nothing like what was advertised. I want a full refund."
    },
    {
        "parent_id": "P009",
        "subject": "Great experience!",
        "message": "Just wanted to say my daughter's grades improved so much since using TeenCare tutoring. The AI progress tracking is amazing! Thank you!"
    },
    {
        "parent_id": "P010",
        "subject": "Data privacy concern",
        "message": "I read your privacy policy and I'm concerned about how my child's chat data is being used for AI training. Can you clarify your data retention policy?"
    }
]

PARENT_PROFILES = {
    "P001": {"name": "Nguyen Van A", "tier": "premium", "tenure_months": 14, "tickets_last_30d": 3, "churn_risk": "high"},
    "P002": {"name": "Tran Thi B", "tier": "basic", "tenure_months": 2, "tickets_last_30d": 0, "churn_risk": "low"},
    "P003": {"name": "Le Van C", "tier": "premium", "tenure_months": 8, "tickets_last_30d": 0, "churn_risk": "medium"},
    "P004": {"name": "Pham Thi D", "tier": "premium", "tenure_months": 6, "tickets_last_30d": 1, "churn_risk": "low"},
    "P005": {"name": "Hoang Van E", "tier": "basic", "tenure_months": 1, "tickets_last_30d": 0, "churn_risk": "low"},
    "P006": {"name": "Vo Thi F", "tier": "premium", "tenure_months": 10, "tickets_last_30d": 0, "churn_risk": "low"},
    "P007": {"name": "Dao Van G", "tier": "basic", "tenure_months": 4, "tickets_last_30d": 2, "churn_risk": "medium"},
    "P008": {"name": "Bui Thi H", "tier": "premium", "tenure_months": 0, "tickets_last_30d": 1, "churn_risk": "high"},
    "P009": {"name": "Ly Van I", "tier": "premium", "tenure_months": 5, "tickets_last_30d": 0, "churn_risk": "low"},
    "P010": {"name": "Ngo Thi K", "tier": "basic", "tenure_months": 3, "tickets_last_30d": 1, "churn_risk": "medium"},
}

FAQ_DATABASE = [
    {"id": 1, "question": "How to access screen time reports?", "answer": "Go to Dashboard > Reports > Weekly Screen Time. Reports are generated every Sunday at 8pm."},
    {"id": 2, "question": "What's included in Premium?", "answer": "Premium includes: unlimited tutoring sessions, AI progress tracking, priority support, and family sharing (up to 3 children)."},
    {"id": 3, "question": "How to cancel subscription?", "answer": "Go to Settings > Subscription > Cancel. You'll retain access until the end of your billing period. For refunds within 7 days, contact support."},
    {"id": 4, "question": "How to change tutor schedule?", "answer": "Go to Schedule > My Sessions > click the session > Reschedule. Changes must be made 24 hours in advance."},
    {"id": 5, "question": "What is your refund policy?", "answer": "Full refund within 7 days of purchase. After 7 days, prorated refund for unused months. Contact billing@teencare.com."},
    {"id": 6, "question": "How is my child's data used?", "answer": "We use anonymized, aggregated data to improve our AI models. Individual chat data is never sold. Parents can request data deletion at any time via Settings > Privacy > Delete My Data."},
    {"id": 7, "question": "How to report bullying?", "answer": "Go to Safety > Report Incident. All reports are reviewed by our Trust & Safety team within 2 hours. For immediate danger, call emergency services."},
    {"id": 8, "question": "App crashing - troubleshooting", "answer": "1) Clear app cache. 2) Update to latest version. 3) Restart device. If issue persists, email tech@teencare.com with device model and Android/iOS version."},
]

ESCALATION_RULES = {
    "safety": {"auto_escalate": True, "reason": "All safety-related tickets require human review"},
    "complaint": {"threshold_risk": "medium", "reason": "Complaints from premium users or with high churn risk escalate"},
    "billing": {"threshold_risk": "high", "reason": "Only billing disputes (not questions) need human review"},
    "scheduling": {"auto_escalate": False, "reason": "Scheduling changes are low-risk, handle automatically"},
    "general": {"auto_escalate": False, "reason": "General inquiries can be auto-handled"},
}
