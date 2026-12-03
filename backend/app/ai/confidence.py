"""Confidence Engine - how sure are we about the diagnosis?

The score combines:
- how clear-cut the detected problem category is, and
- how many independent evidence sources agree (pod state, logs, events,
  restart count, deployment, network).
When the LLM also gives a confidence, the final score blends both.
"""

from app.ai.categories import CATEGORY_BASE_CONFIDENCE

SOURCE_REASONS = {
    "pod_state": "Pod state = {status}",
    "logs": "Logs contain matching error lines",
    "events": "Kubernetes events confirm the failure",
    "restart_count": "Restart count ({restarts}) confirms repeated failures",
    "deployment": "Deployment status shows unavailable replicas",
    "network": "Service/network inspection confirms the issue",
}


def evidence_confidence(signal: dict | None, collection_errors: int = 0) -> tuple[int, list[str]]:
    if not signal:
        return 40, ["No strong rule-based signal - diagnosis relies on AI interpretation"]

    base = CATEGORY_BASE_CONFIDENCE.get(signal["category"], 45)
    sources = signal.get("sources") or []
    score = base + 4 * max(0, len(sources) - 1)
    if collection_errors:
        score -= 8 * collection_errors

    status = ""
    first = (signal.get("evidence") or [""])[0]
    if "status=" in first:
        status = first.split("status=")[1].split()[0]
    restarts = (signal.get("details") or {}).get("restarts", 0)

    reasons = []
    for src in sources:
        template = SOURCE_REASONS.get(src)
        if template:
            reasons.append(template.format(status=status or signal["title"], restarts=restarts))
    if signal["category"] == "missing_env" and (signal.get("details") or {}).get("env_vars"):
        reasons.append(f"Logs name the missing variable(s): {', '.join(signal['details']['env_vars'])}")
    if collection_errors:
        reasons.append(f"{collection_errors} evidence source(s) could not be collected")

    return max(10, min(97, score)), reasons


def final_confidence(llm_confidence: int | None, evidence_score: int, llm_matches_signal: bool) -> int:
    if llm_confidence is None:
        return evidence_score
    blended = 0.6 * llm_confidence + 0.4 * evidence_score
    if not llm_matches_signal:
        blended -= 7  # the LLM disagrees with the rule-based signal
    return max(5, min(99, int(round(blended))))


def level(score: int) -> str:
    if score >= 80:
        return "high"
    if score >= 55:
        return "medium"
    return "low"
