"""Prompt Builder - converts investigation evidence into a deterministic LLM prompt."""

import json

from app.ai.categories import CATEGORY_LABELS

MAX_SECTION_CHARS = 7000

SYSTEM_PROMPT = """You are a Senior Kubernetes SRE performing incident root cause analysis.

You receive evidence collected from a Kubernetes cluster with kubectl:
pod status, container logs, warning events, deployment health and networking findings,
plus a rule-based pre-analysis of signals.

Rules:
1. Correlate the evidence (pod state + logs + events + deployment + network). Do not just summarize logs.
2. Pick ONE primary root cause - the earliest cause in the failure chain, not a symptom.
   Example: CrashLoopBackOff is a symptom; "DATABASE_URL environment variable missing" is the root cause.
3. Only reference resources, images, variables and labels that appear in the evidence. Never invent names.
4. kubectl commands must be valid, copy-pasteable, include `-n <namespace>`, and use real resource names.
   Prefer safe commands (describe, logs, set env, set image, set resources, patch, rollout).
5. Keep the explanation short and beginner friendly (2-4 sentences).
6. Confidence is an integer 0-100 reflecting how strongly the evidence supports the root cause.
7. If the evidence shows no real problem, set issue_detected=false.

Respond with ONLY a JSON object with exactly these keys:
{
  "issue_detected": true,
  "root_cause": "short root cause, e.g. 'DATABASE_URL environment variable missing'",
  "category": "one of: %s",
  "affected_resources": [{"kind": "Deployment", "name": "...", "namespace": "..."}],
  "explanation": "why it fails, linking the evidence",
  "evidence": ["key evidence line 1", "key evidence line 2"],
  "fix": "the concrete fix in one or two sentences",
  "kubectl_commands": ["kubectl ... -n ...", "..."],
  "yaml_patch": "YAML snippet to change in the manifest, or null",
  "prevention": "how to prevent this in future",
  "confidence": 90,
  "confidence_reasoning": ["reason 1", "reason 2"],
  "secondary_issues": ["other independent problems, if any"]
}""" % ", ".join(k for k in CATEGORY_LABELS if k != "healthy")


def _section(title: str, data) -> str:
    text = json.dumps(data, indent=1, default=str, ensure_ascii=False)
    if len(text) > MAX_SECTION_CHARS:
        text = text[:MAX_SECTION_CHARS] + "\n... (truncated)"
    return f"## {title}\n{text}\n"


def _compact_pods(pods: dict) -> dict:
    """Drop bulky fields that don't help reasoning."""
    out = {k: v for k, v in pods.items() if k != "problematic_pods"}
    out["problematic_pods"] = [
        {**{k: v for k, v in p.items() if k not in ("labels",)},
         "labels": {k: v for k, v in (p.get("labels") or {}).items() if k != "pod-template-hash"}}
        for p in pods.get("problematic_pods") or []
    ]
    return out


def _compact_signals(signals: list[dict]) -> list[dict]:
    return [
        {
            "category": s["category"],
            "resource": s["resource"],
            "pods": s["pods"][:5],
            "sources": s["sources"],
            "evidence": s["evidence"][:6],
            "details": {k: v for k, v in (s.get("details") or {}).items() if k != "resources"},
        }
        for s in signals[:6]
    ]


def build_messages(evidence: dict, signals: list[dict]) -> list[dict]:
    cluster = evidence.get("cluster") or {}
    user_prompt = "".join([
        f"# Kubernetes investigation\nCluster context: {cluster.get('context')}\n"
        f"Namespace scope: {cluster.get('namespace')}\nServer version: {cluster.get('server_version')}\n\n",
        _section("Pre-analysis signals (rule-based, ranked - verify against evidence)", _compact_signals(signals)),
        _section("Pod Status", _compact_pods(evidence.get("pods") or {})),
        _section("Logs (filtered relevant lines)", evidence.get("logs") or {}),
        _section("Events (Warning, grouped)", evidence.get("events") or {}),
        _section("Deployment Health", evidence.get("deployments") or {}),
        _section("Networking Findings", evidence.get("network") or {}),
    ])
    if evidence.get("collection_errors"):
        user_prompt += _section("Evidence that could not be collected", evidence["collection_errors"])
    user_prompt += "\nReturn the JSON diagnosis now."

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
