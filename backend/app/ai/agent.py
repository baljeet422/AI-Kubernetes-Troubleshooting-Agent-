"""AI Kubernetes Agent - Senior SRE reasoning over the investigation evidence.

Flow:
  evidence -> Root Cause Analyzer (signals) -> Prompt Builder -> LLM (OpenRouter)
           -> parse diagnosis -> Fix Recommendation Engine -> Confidence Engine

If no unhealthy resources are found, the LLM is not called.
If the LLM fails or is not configured, a rule-based diagnosis is returned
together with a warning, so the user always gets an answer.
"""

from loguru import logger

from app.ai import confidence as confidence_engine
from app.ai.categories import label
from app.ai.fix_recommender import is_read_only, normalize_commands, rule_based_fix
from app.ai.llm_client import LLMError, OpenRouterClient
from app.ai.prompt_builder import build_messages
from app.ai.root_cause_analyzer import detect_signals, parse_llm_diagnosis
from app.core.config import settings

LLM_ERROR_HINTS = {
    "missing_api_key": "Set OPENROUTER_API_KEY in backend/.env to enable AI reasoning.",
    "auth_failed": "Check that OPENROUTER_API_KEY is valid.",
    "insufficient_credits": "Add credits to the OpenRouter account.",
    "model_not_found": "Set OPENROUTER_MODEL to a valid OpenRouter model id.",
    "rate_limited": "Wait a moment and retry.",
    "timeout": "The model was slow to respond; retry or choose a faster model.",
    "truncated": "Raise LLM_MAX_TOKENS in backend/.env or choose a model that does not spend tokens on hidden reasoning.",
    "empty_response": "Retry, or choose a different OPENROUTER_MODEL.",
}


class KubernetesAIAgent:
    def __init__(self, llm: OpenRouterClient | None = None):
        self.llm = llm or OpenRouterClient()

    def diagnose(self, evidence: dict) -> dict:
        context = (evidence.get("cluster") or {}).get("context", "")
        signals = detect_signals(evidence)
        collection_errors = len(evidence.get("collection_errors") or [])
        logger.info("Detected {} signal(s): {}", len(signals), [s["category"] for s in signals])

        if not signals:
            return self._healthy(evidence)

        top = signals[0]
        rule = rule_based_fix(top, context)
        evidence_score, evidence_reasons = confidence_engine.evidence_confidence(top, collection_errors)
        warnings: list[str] = []

        try:
            raw = self.llm.chat(build_messages(evidence, signals))
            llm = parse_llm_diagnosis(raw)
        except LLMError as exc:
            hint = LLM_ERROR_HINTS.get(exc.code, "")
            warnings.append(f"AI reasoning unavailable ({exc.message}). Showing rule-based diagnosis. {hint}".strip())
            return self._from_rules(top, signals, rule, evidence_score, evidence_reasons, warnings)
        except (ValueError, TypeError) as exc:
            logger.warning("Could not parse LLM answer: {}", exc)
            warnings.append("The AI answer could not be parsed. Showing rule-based diagnosis.")
            return self._from_rules(top, signals, rule, evidence_score, evidence_reasons, warnings)

        if not llm.issue_detected:
            # The LLM thinks it's fine, but rules found something: trust evidence, flag it.
            warnings.append("The AI did not confirm an issue; showing the rule-based finding.")
            return self._from_rules(top, signals, rule, evidence_score, evidence_reasons, warnings)

        commands = normalize_commands(llm.kubectl_commands, context)
        if len(commands) < 2:
            # Top up with read-only verification commands only, so we never mix a
            # second, conflicting fix (e.g. a differently named secret) into the AI's plan.
            commands += [c for c in rule["commands"] if c not in commands and is_read_only(c)]
            commands = commands[:6]

        matches = llm.category == top["category"] or llm.category == "other"
        score = confidence_engine.final_confidence(llm.confidence, evidence_score, matches)
        reasons = llm.confidence_reasoning or evidence_reasons

        return {
            "issue_detected": True,
            "root_cause": llm.root_cause,
            "category": llm.category if llm.category != "other" else top["category"],
            "category_label": label(llm.category if llm.category != "other" else top["category"]),
            "explanation": llm.explanation or rule["explanation"],
            "evidence": llm.evidence or top["evidence"][:6],
            "fix": llm.fix or rule["fix"],
            "kubectl_command": commands[0] if commands else None,
            "kubectl_commands": commands,
            "yaml_patch": llm.yaml_patch or rule.get("yaml_patch"),
            "prevention": llm.prevention or rule["prevention"],
            "confidence": score,
            "confidence_level": confidence_engine.level(score),
            "confidence_reasoning": reasons,
            "affected_resources": [r.model_dump() for r in llm.affected_resources] or [top["resource"]],
            "secondary_issues": llm.secondary_issues or _secondary(signals),
            "signals": _signal_summary(signals),
            "source": "ai",
            "model": settings.openrouter_model,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------

    @staticmethod
    def _from_rules(top, signals, rule, score, reasons, warnings) -> dict:
        return {
            "issue_detected": True,
            "root_cause": rule["root_cause"],
            "category": top["category"],
            "category_label": label(top["category"]),
            "explanation": rule["explanation"],
            "evidence": top["evidence"][:6],
            "fix": rule["fix"],
            "kubectl_command": rule["commands"][0] if rule["commands"] else None,
            "kubectl_commands": rule["commands"],
            "yaml_patch": rule.get("yaml_patch"),
            "prevention": rule["prevention"],
            "confidence": score,
            "confidence_level": confidence_engine.level(score),
            "confidence_reasoning": reasons,
            "affected_resources": [top["resource"]],
            "secondary_issues": _secondary(signals),
            "signals": _signal_summary(signals),
            "source": "rule_based",
            "model": None,
            "warnings": warnings,
        }

    @staticmethod
    def _healthy(evidence: dict) -> dict:
        pods = evidence.get("pods") or {}
        events = evidence.get("events") or {}
        notes = []
        if events.get("total_warning_groups"):
            notes.append(f"{events['total_warning_groups']} warning event group(s) were seen, "
                         "but no resource is currently unhealthy.")
        if evidence.get("collection_errors"):
            notes.append("Some evidence could not be collected: "
                         + ", ".join(e["section"] for e in evidence["collection_errors"]))
        return {
            "issue_detected": False,
            "root_cause": "No critical Kubernetes issues detected",
            "category": "healthy",
            "category_label": label("healthy"),
            "explanation": (f"Cluster appears healthy. {pods.get('healthy_pods', 0)} of "
                            f"{pods.get('total_pods', 0)} pods are running normally and no deployment "
                            "or service problems were found."),
            "evidence": [],
            "fix": "No action required.",
            "kubectl_command": None,
            "kubectl_commands": [],
            "yaml_patch": None,
            "prevention": "Keep monitoring; run another investigation when an incident is reported.",
            "confidence": 90 if not evidence.get("collection_errors") else 60,
            "confidence_level": "high" if not evidence.get("collection_errors") else "medium",
            "confidence_reasoning": ["No unhealthy pods, deployments or services were detected"],
            "affected_resources": [],
            "secondary_issues": [],
            "signals": [],
            "source": "healthy",
            "model": None,
            "warnings": notes,
        }


def _secondary(signals: list[dict]) -> list[str]:
    return [
        f"{label(s['category'])}: {s['resource'].get('kind')} {s['resource'].get('namespace')}/{s['resource'].get('name')}"
        for s in signals[1:5]
    ]


def _signal_summary(signals: list[dict]) -> list[dict]:
    return [
        {"category": s["category"], "label": label(s["category"]), "resource": s["resource"],
         "sources": s["sources"], "pods": s["pods"][:5]}
        for s in signals[:8]
    ]
