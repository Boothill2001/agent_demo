"""
ERROR SCENARIOS DEMO — Cách AI system xử lý khi mọi thứ go wrong.

Usage:
    python error_scenarios_demo.py

INTERVIEW NOTE — Đây là thứ phân biệt junior vs senior:
  Junior: "Agent chạy đúng, mọi thứ works!"
  Senior: "Agent works 95% thời gian. 5% còn lại: LLM hallucinate, API timeout,
           JSON parse fail, tool trả rác, user input garbage. Tôi handle HẾT."

Q: "Kể một lần AI system fail trong production?"
A: "LLM đột nhiên thay đổi output format — trước trả JSON object, sau bản update
    trả JSON trong markdown code block. Parse fail → hàng trăm tickets bị classify sai
    → auto-send high-risk responses. Fix: 1) Strip markdown wrapper trước khi parse,
    2) Add output validation against schema, 3) Circuit breaker: nếu parse fail > 10%
    trong 5 phút → stop auto-send, route ALL to HITL."

Q: "Làm sao prevent AI hallucination?"
A: "4 layers: 1) Constrain output format (structured JSON, enum values),
    2) Ground responses in retrieved context (RAG/tools — don't make stuff up),
    3) Post-process validation (check response references real data),
    4) HITL for high-stakes outputs (human catches what code misses)."
"""

import json
import time
from config import client, MODEL

class C:
    H = '\033[95m'; B = '\033[94m'; G = '\033[92m'; Y = '\033[93m'
    R = '\033[91m'; BOLD = '\033[1m'; DIM = '\033[2m'; END = '\033[0m'


def scenario_header(num, title, description):
    print(f"\n{C.H}{'═'*70}")
    print(f"  SCENARIO {num}: {title}")
    print(f"  {description}")
    print(f"{'═'*70}{C.END}\n")


# ═══════════════════════════════════════════════════════════════
# SCENARIO 1: LLM returns invalid JSON
# ═══════════════════════════════════════════════════════════════
def scenario_json_parse_failure():
    scenario_header(1, "JSON PARSE FAILURE",
        "LLM trả về text thay vì JSON — phải handle gracefully")

    bad_responses = [
        'Sure! Here is the classification:\n```json\n{"category": "billing", "risk_level": "high"}\n```',
        'The category is billing and the risk is medium.',
        '{"category": "billing", "risk_level": "high",}',  # trailing comma
        '',  # empty response
    ]

    for i, raw in enumerate(bad_responses):
        print(f"  {C.Y}Test {i+1}:{C.END} {repr(raw[:60])}")

        # Robust parsing with fallbacks
        result = robust_json_parse(raw)
        status = f"{C.G}OK{C.END}" if result["parsed"] else f"{C.R}FALLBACK{C.END}"
        print(f"         [{status}] → {result['data']}\n")


def robust_json_parse(raw: str) -> dict:
    """
    Production-grade JSON parsing with multiple fallback strategies.

    INTERVIEW NOTE:
    Thứ tự thử: 1) Direct parse, 2) Strip markdown, 3) Regex extract,
    4) Default safe values. NEVER crash — always return usable result.
    """
    # Strategy 1: Direct parse
    try:
        data = json.loads(raw)
        return {"parsed": True, "strategy": "direct", "data": data}
    except (json.JSONDecodeError, TypeError):
        pass

    # Strategy 2: Strip markdown code blocks
    import re
    json_match = re.search(r'```(?:json)?\s*([\s\S]*?)```', raw)
    if json_match:
        try:
            data = json.loads(json_match.group(1))
            return {"parsed": True, "strategy": "markdown_strip", "data": data}
        except json.JSONDecodeError:
            pass

    # Strategy 3: Find JSON-like substring
    json_match = re.search(r'\{[^{}]*\}', raw)
    if json_match:
        try:
            cleaned = re.sub(r',\s*}', '}', json_match.group(0))  # fix trailing comma
            data = json.loads(cleaned)
            return {"parsed": True, "strategy": "regex_extract", "data": data}
        except json.JSONDecodeError:
            pass

    # Strategy 4: Safe default
    return {
        "parsed": False,
        "strategy": "default_fallback",
        "data": {"category": "general", "risk_level": "medium", "reasoning": "Parse failed — safe default"}
    }


# ═══════════════════════════════════════════════════════════════
# SCENARIO 2: LLM Hallucination Detection
# ═══════════════════════════════════════════════════════════════
def scenario_hallucination():
    scenario_header(2, "HALLUCINATION DETECTION",
        "LLM bịa thông tin không có trong knowledge base")

    # Simulate LLM response that hallucinated a feature
    ai_response = "You can access the live video tutoring feature by going to Dashboard > Live Video. Our AI tutors are available 24/7 for video calls."

    known_features = [
        "screen time monitoring", "weekly reports", "AI tutoring sessions",
        "priority support", "family dashboard", "content filtering",
        "chat monitoring", "progress tracking", "scheduling"
    ]

    print(f"  {C.BOLD}AI Response:{C.END}")
    print(f"  \"{ai_response}\"\n")

    # Check for hallucinated claims
    hallucination_flags = []
    if "video" in ai_response.lower() and "video" not in " ".join(known_features).lower():
        hallucination_flags.append("'live video tutoring' — not a real feature")
    if "24/7" in ai_response and "AI tutoring" in ai_response:
        hallucination_flags.append("'24/7 AI video calls' — not offered")

    if hallucination_flags:
        print(f"  {C.R}⚠ HALLUCINATION DETECTED:{C.END}")
        for flag in hallucination_flags:
            print(f"    • {flag}")
        print(f"\n  {C.Y}ACTION: Route to HITL queue instead of auto-send{C.END}")
        print(f"  {C.Y}REASON: Response contains claims not in knowledge base{C.END}")
    else:
        print(f"  {C.G}✓ No hallucination detected{C.END}")

    print(f"\n  {C.BOLD}Prevention strategies:{C.END}")
    print(f"  1. Ground responses in retrieved docs (RAG)")
    print(f"  2. Validate response against known features list")
    print(f"  3. Prompt: 'Only use information from provided context'")
    print(f"  4. Post-processing: flag responses mentioning unknown features")


# ═══════════════════════════════════════════════════════════════
# SCENARIO 3: API Timeout & Circuit Breaker
# ═══════════════════════════════════════════════════════════════
def scenario_circuit_breaker():
    scenario_header(3, "CIRCUIT BREAKER PATTERN",
        "LLM API slow/down — system degrades gracefully")

    class CircuitBreaker:
        """
        INTERVIEW NOTE:
        Circuit breaker prevents cascade failures when external service is down.
        States: CLOSED (normal) → OPEN (failing, use fallback) → HALF-OPEN (testing recovery)

        Q: "Tại sao cần circuit breaker cho LLM API?"
        A: "LLM API timeout = 30-60s. Nếu 100 requests đang chờ, mỗi cái timeout 30s
            → thread pool exhausted → toàn bộ app hang. Circuit breaker: sau 5 failures,
            STOP gọi API 60s, trả fallback response ngay lập tức (<1ms vs 30s timeout)."
        """
        def __init__(self, failure_threshold=5, reset_timeout=60):
            self.failure_count = 0
            self.failure_threshold = failure_threshold
            self.reset_timeout = reset_timeout
            self.state = "CLOSED"
            self.last_failure_time = 0

        def call(self, func, *args, **kwargs):
            if self.state == "OPEN":
                if time.time() - self.last_failure_time > self.reset_timeout:
                    self.state = "HALF_OPEN"
                    print(f"    State: {C.Y}HALF_OPEN{C.END} (testing recovery)")
                else:
                    print(f"    State: {C.R}OPEN{C.END} — returning fallback immediately")
                    return None  # Use fallback

            try:
                result = func(*args, **kwargs)
                if self.state == "HALF_OPEN":
                    self.state = "CLOSED"
                    self.failure_count = 0
                    print(f"    State: {C.G}CLOSED{C.END} (recovered!)")
                return result
            except Exception as e:
                self.failure_count += 1
                self.last_failure_time = time.time()
                print(f"    Failure #{self.failure_count}: {e}")
                if self.failure_count >= self.failure_threshold:
                    self.state = "OPEN"
                    print(f"    State: {C.R}OPEN{C.END} — circuit tripped!")
                return None

    cb = CircuitBreaker(failure_threshold=3, reset_timeout=5)

    def fake_api_call(should_fail=False):
        if should_fail:
            raise TimeoutError("LLM API timeout after 30s")
        return {"response": "Success!"}

    print(f"  Simulating API failures:\n")

    # Normal calls
    for i in range(2):
        print(f"  Call {i+1}: success")
        cb.call(fake_api_call, should_fail=False)

    # Failing calls → trigger circuit breaker
    for i in range(3):
        print(f"  Call {i+3}: failing...")
        cb.call(fake_api_call, should_fail=True)

    # Circuit open → immediate fallback
    print(f"\n  Call 6: circuit is OPEN")
    result = cb.call(fake_api_call)
    print(f"    Result: {C.Y}fallback response (no API call made){C.END}")

    print(f"\n  {C.BOLD}Fallback response for agent:{C.END}")
    print(f"  \"We're experiencing high demand. Your ticket has been queued")
    print(f"   for manual review. Expected response within 2 hours.\"")


# ═══════════════════════════════════════════════════════════════
# SCENARIO 4: Classification drift detection
# ═══════════════════════════════════════════════════════════════
def scenario_drift_detection():
    scenario_header(4, "CLASSIFICATION DRIFT DETECTION",
        "Category distribution thay đổi bất thường → cảnh báo")

    # Historical baseline (normal distribution)
    baseline = {"billing": 0.25, "general": 0.35, "safety": 0.10, "scheduling": 0.20, "complaint": 0.10}

    # Current distribution (something shifted!)
    current = {"billing": 0.15, "general": 0.20, "safety": 0.35, "scheduling": 0.15, "complaint": 0.15}

    print(f"  {C.BOLD}Baseline distribution (last 30 days):{C.END}")
    for cat, pct in baseline.items():
        bar = '█' * int(pct * 40) + '░' * (40 - int(pct * 40))
        print(f"    {cat:12s} [{bar}] {pct*100:.0f}%")

    print(f"\n  {C.BOLD}Current distribution (today):{C.END}")
    alerts = []
    for cat, pct in current.items():
        bar = '█' * int(pct * 40) + '░' * (40 - int(pct * 40))
        diff = pct - baseline[cat]
        color = C.R if abs(diff) > 0.10 else C.Y if abs(diff) > 0.05 else C.G
        sign = '+' if diff > 0 else ''
        alert_marker = " ⚠ DRIFT!" if abs(diff) > 0.10 else ""
        print(f"    {cat:12s} [{bar}] {pct*100:.0f}% ({sign}{diff*100:.0f}%){color}{alert_marker}{C.END}")
        if abs(diff) > 0.10:
            alerts.append(f"{cat}: {sign}{diff*100:.0f}% shift")

    if alerts:
        print(f"\n  {C.R}⚠ DRIFT ALERT — investigate:{C.END}")
        for a in alerts:
            print(f"    • {a}")
        print(f"\n  {C.BOLD}Possible causes:{C.END}")
        print(f"  • Prompt change affected classification accuracy")
        print(f"  • Real shift in user behavior (e.g., safety incident trending)")
        print(f"  • Model update changed output distribution")
        print(f"\n  {C.BOLD}Action:{C.END}")
        print(f"  • Check recent prompt changes")
        print(f"  • Sample & manually review tickets classified as 'safety'")
        print(f"  • If real shift → update baseline, notify ops team")


def main():
    print(f"\n{C.H}{'='*70}")
    print(f"  ERROR SCENARIOS — Production AI Failure Modes")
    print(f"  What separates junior from senior engineers")
    print(f"{'='*70}{C.END}")

    scenario_json_parse_failure()
    scenario_hallucination()
    scenario_circuit_breaker()
    scenario_drift_detection()

    print(f"\n{C.H}{'='*70}")
    print(f"  SUMMARY — 4 Production Failure Patterns")
    print(f"{'='*70}{C.END}")
    print(f"""
  1. {C.BOLD}JSON Parse Failure{C.END}
     → Multi-strategy parsing + safe defaults. Never crash.

  2. {C.BOLD}Hallucination{C.END}
     → Ground in RAG/tools + validate against known facts + HITL.

  3. {C.BOLD}API Timeout{C.END}
     → Circuit breaker + graceful degradation + queue for manual.

  4. {C.BOLD}Classification Drift{C.END}
     → Monitor distributions + alert on shift + investigate root cause.

  {C.Y}Key principle: AI systems fail SILENTLY. Unlike crashes (obvious),
  AI errors look like valid output. That's why monitoring + HITL exist.{C.END}
""")


if __name__ == "__main__":
    main()
