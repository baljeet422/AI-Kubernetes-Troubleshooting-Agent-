"""Root Cause Analyzer.

Two jobs:
1. `detect_signals` - deterministic correlation of pod state + logs + events +
   deployments + networking into ranked "signals". These are given to the LLM
   as a pre-analysis and are also the basis of the rule-based fallback.
2. `parse_llm_diagnosis` - turn the LLM's JSON answer into a validated dict.
"""

import json
import re

from pydantic import BaseModel, Field, field_validator

from app.ai.categories import CATEGORY_LABELS, CATEGORY_SEVERITY, label

ENV_VAR_PATTERN = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")
IGNORED_ENV_WORDS = {"ERROR", "FATAL", "WARN", "INFO", "DEBUG"}


# ---------------------------------------------------------------------------
# 1. Signal detection
# ---------------------------------------------------------------------------

def detect_signals(evidence: dict) -> list[dict]:
    pods = (evidence.get("pods") or {}).get("problematic_pods") or []
    logs_by_pod = {
        (p["namespace"], p["pod"]): p for p in (evidence.get("logs") or {}).get("pods") or []
    }
    events = (evidence.get("events") or {}).get("warnings") or []
    deployments = (evidence.get("deployments") or {}).get("unhealthy_deployments") or []
    network = evidence.get("network") or {}

    signals: dict[tuple, dict] = {}

    def add(category: str, resource: dict, evidence_lines: list[str], sources: set[str],
            details: dict | None = None, pod_name: str | None = None) -> dict:
        key = (category, resource.get("namespace"), resource.get("kind"), resource.get("name"))
        sig = signals.get(key)
        if not sig:
            sig = signals[key] = {
                "category": category,
                "title": label(category),
                "resource": resource,
                "pods": [],
                "evidence": [],
                "sources": set(),
                "severity": CATEGORY_SEVERITY.get(category, 3),
                "details": {},
            }
        if pod_name and pod_name not in sig["pods"]:
            sig["pods"].append(pod_name)
        for line in evidence_lines:
            if line and line not in sig["evidence"] and len(sig["evidence"]) < 12:
                sig["evidence"].append(line)
        sig["sources"].update(sources)
        for k, v in (details or {}).items():
            if isinstance(v, list):
                sig["details"].setdefault(k, [])
                sig["details"][k] += [x for x in v if x not in sig["details"][k]]
            else:
                sig["details"].setdefault(k, v)
        return sig

    # ---- pods (+ their logs and events) ----
    for pod in pods:
        ns, name = pod["namespace"], pod["name"]
        resource = pod.get("owner") or {"kind": "Pod", "name": name}
        resource = {**resource, "namespace": ns}
        pod_events = [e for e in events if e.get("namespace") == ns and e.get("object_name") == name]
        pod_logs = logs_by_pod.get((ns, name)) or {}
        log_categories = {c for ct in pod_logs.get("containers", []) for c in ct.get("categories", [])}
        log_lines = [ln for ct in pod_logs.get("containers", []) for ln in ct.get("relevant_lines", [])]

        lines = [f"Pod {ns}/{name} status={pod['status']} reason={pod.get('reason') or '-'} "
                 f"restarts={pod['restarts']}"]
        if pod.get("message"):
            lines.append(f"Pod message: {pod['message']}")
        lines += [f"Log: {ln}" for ln in log_lines[:4]]
        lines += [f"Event {e['reason']} x{e['count']}: {e['message']}" for e in pod_events[:3]]
        sources = {"pod_state"}
        if log_lines:
            sources.add("logs")
        if pod_events:
            sources.add("events")
        if pod["restarts"] >= 3:
            sources.add("restart_count")

        bad = next((c for c in pod.get("containers", []) if c["reason"] or c["last_termination_reason"]), None)
        spec = next((s for s in pod.get("container_specs", []) if bad and s["name"] == bad["name"]),
                    (pod.get("container_specs") or [{}])[0])
        details = {
            "container": (bad or {}).get("name") or spec.get("name"),
            "image": (bad or {}).get("image") or spec.get("image"),
            "resources": spec.get("resources"),
            "restarts": pod["restarts"],
        }

        status = pod["status"]
        event_text = " ".join(e["message"] for e in pod_events).lower()
        category = _pod_category(status, log_categories, pod_events, event_text, pod.get("message", ""))
        if category == "missing_env":
            details["env_vars"] = _env_vars_from_logs(log_lines, spec)
        if category == "config_error":
            raw_text = " ".join([pod.get("message", "")] + [e["message"] for e in pod_events])
            details["missing_refs"] = _missing_refs(raw_text)
        add(category, resource, lines, sources, details, pod_name=name)

    # ---- deployments: attach to existing pod signal or create a rollout signal ----
    for dep in deployments:
        resource = {"kind": "Deployment", "name": dep["name"], "namespace": dep["namespace"]}
        line = f"Deployment {dep['namespace']}/{dep['name']}: {'; '.join(dep['issues'])}"
        related = [s for s in signals.values() if s["resource"].get("kind") == "Deployment"
                   and s["resource"]["name"] == dep["name"] and s["resource"]["namespace"] == dep["namespace"]]
        if related:
            for s in related:
                s["evidence"].append(line)
                s["sources"].add("deployment")
        else:
            add("rollout_failure", resource, [line], {"deployment"},
                {"images": dep.get("images"), "conditions": dep.get("conditions")})

    # ---- networking ----
    for issue in network.get("service_issues") or []:
        resource = {"kind": "Service", "name": issue["service"], "namespace": issue["namespace"]}
        line = f"Service {issue['namespace']}/{issue['service']}: {issue['message']}"
        if issue["issue"] == "selector_mismatch":
            extra = []
            for sp in issue.get("similar_pods") or []:
                if sp.get("mismatched_keys"):
                    extra.append(f"Pod {sp['pod']} has labels {sp['mismatched_keys']}")
            add("selector_mismatch", resource, [line] + extra, {"network"},
                {"selector": issue.get("selector"), "similar_pods": issue.get("similar_pods") or []})
        elif issue["issue"] == "no_ready_endpoints":
            # If the backing pods are already flagged, the service problem is a symptom
            matched = set(issue.get("matching_pods") or [])
            related = [s for s in signals.values() if matched & set(s["pods"])]
            if related:
                for s in related:
                    s["evidence"].append(line)
                    s["sources"].add("network")
            else:
                add("no_endpoints", resource, [line], {"network"}, {"matching_pods": list(matched)})
        elif issue["issue"] == "target_port_mismatch":
            add("port_mismatch", resource, [line], {"network"}, {"ports": issue.get("ports")})

    dns = network.get("dns") or {}
    if dns.get("healthy") is False:
        add("dns_failure", {"kind": "Deployment", "name": "coredns", "namespace": "kube-system"},
            [f"CoreDNS pods not ready: {dns.get('unhealthy_dns_pods')}"], {"network"})

    result = list(signals.values())
    for s in result:
        s["sources"] = sorted(s["sources"])
    result.sort(key=lambda s: (s["severity"], len(s["sources"]), len(s["pods"])), reverse=True)
    return result


def _pod_category(status: str, log_cats: set[str], pod_events: list[dict],
                  event_text: str, message: str) -> str:
    if status == "OOMKilled":
        return "oom_killed"
    if status in ("ImagePullBackOff", "ErrImagePull", "InvalidImageName"):
        return "image_pull"
    if status == "CreateContainerConfigError":
        return "config_error"
    if status in ("Pending", "ContainerCreating"):
        reasons = {e["reason"] for e in pod_events}
        text = (event_text + " " + message).lower()
        if "FailedMount" in reasons or "FailedAttachVolume" in reasons or "persistentvolumeclaim" in text:
            return "storage"
        if "insufficient" in text or "too many pods" in text:
            return "resource_exhaustion"
        return "pending"
    if status == "Evicted":
        return "resource_exhaustion"
    if status == "NotReady":
        return "probe_failure"
    # CrashLoopBackOff / Error / RunContainerError / CreateContainerError / Failed
    if "missing_env" in log_cats:
        return "missing_env"
    if "dns_failure" in log_cats:
        return "dns_failure"
    if "connection_failure" in log_cats:
        return "connection_failure"
    if any(e["reason"] == "Unhealthy" and "liveness" in e["message"].lower() for e in pod_events):
        return "probe_failure"
    if "oom" in log_cats:
        return "oom_killed"
    return "crash_loop"


def _env_vars_from_logs(log_lines: list[str], spec: dict) -> list[str]:
    defined = {e["name"] for e in spec.get("env") or []}
    found = []
    for line in log_lines:
        lowered = line.lower()
        if not any(w in lowered for w in ("missing", "not set", "required", "undefined", "keyerror", "not defined")):
            continue
        for var in ENV_VAR_PATTERN.findall(line):
            if var not in IGNORED_ENV_WORDS and var not in defined and var not in found:
                found.append(var)
    return found[:5]


def _missing_refs(text: str) -> list[str]:
    refs = re.findall(r'(secret|configmap)\s+"([^"]+)"\s+not found', text, flags=re.IGNORECASE)
    refs += re.findall(r'couldn\'t find key (\S+) in (Secret|ConfigMap) ([\w./-]+)', text, flags=re.IGNORECASE)
    out = []
    for r in refs:
        item = f"{r[0].lower()}/{r[1]}" if len(r) == 2 else f"{r[1].lower()}/{r[2].split('/')[-1]} key {r[0]}"
        if item not in out:
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# 2. LLM answer parsing
# ---------------------------------------------------------------------------

class AffectedResource(BaseModel):
    kind: str = ""
    name: str = ""
    namespace: str = ""


class LLMDiagnosis(BaseModel):
    issue_detected: bool = True
    root_cause: str
    category: str = "other"
    affected_resources: list[AffectedResource] = Field(default_factory=list)
    explanation: str = ""
    evidence: list[str] = Field(default_factory=list)
    fix: str = ""
    kubectl_commands: list[str] = Field(default_factory=list)
    yaml_patch: str | None = None
    prevention: str = ""
    confidence: int = 50
    confidence_reasoning: list[str] = Field(default_factory=list)
    secondary_issues: list[str] = Field(default_factory=list)

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence(cls, v):
        if isinstance(v, str):
            digits = re.findall(r"\d+(?:\.\d+)?", v)
            v = float(digits[0]) if digits else 50
        if isinstance(v, float) and v <= 1.0:
            v = v * 100
        return max(0, min(100, int(round(float(v)))))

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, v):
        v = str(v or "other").strip().lower().replace(" ", "_").replace("-", "_")
        return v if v in CATEGORY_LABELS else "other"

    @field_validator("kubectl_commands", "evidence", "confidence_reasoning", "secondary_issues", mode="before")
    @classmethod
    def _as_list(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            return [line.strip() for line in v.splitlines() if line.strip()]
        return [str(x) if not isinstance(x, str) else x for x in v]

    @field_validator("yaml_patch", mode="before")
    @classmethod
    def _yaml(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return v if isinstance(v, str) else json.dumps(v, indent=2)


def parse_llm_diagnosis(text: str) -> LLMDiagnosis:
    """Extract the JSON object from the model output (tolerates ```json fences)."""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("No JSON object in model output")
    data = json.loads(cleaned[start: end + 1])
    return LLMDiagnosis.model_validate(data)
