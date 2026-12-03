"""Events Analyzer - summarizes Kubernetes Warning events.

Detects: FailedScheduling, BackOff, FailedMount, FailedPull / ErrImagePull,
Unhealthy (probe failures), OOM, evictions, failed creates.
"""

from app.kubernetes.kubectl import KubectlExecutor
from app.kubernetes.utils import age_seconds, human_age, truncate

MAX_EVENT_GROUPS = 30

# reason -> category
REASON_CATEGORIES = {
    "FailedScheduling": "scheduling",
    "BackOff": "crash",
    "CrashLoopBackOff": "crash",
    "FailedMount": "storage",
    "FailedAttachVolume": "storage",
    "ProvisioningFailed": "storage",
    "FailedPull": "image",
    "ErrImagePull": "image",
    "ImagePullBackOff": "image",
    "InspectFailed": "image",
    "ErrImageNeverPull": "image",
    "Unhealthy": "probe",
    "ProbeWarning": "probe",
    "OOMKilling": "resources",
    "Evicted": "resources",
    "EvictionThresholdMet": "resources",
    "FreeDiskSpaceFailed": "resources",
    "FailedCreate": "workload",
    "FailedCreatePodSandBox": "network",
    "FailedKillPod": "workload",
    "NodeNotReady": "node",
    "Rebooted": "node",
    "DNSConfigForming": "network",
    "FailedToUpdateEndpoint": "network",
}


def _categorize(reason: str, message: str) -> tuple[str, str]:
    """Return (normalized_reason, category). 'Failed' events are split by message."""
    msg = message.lower()
    if reason == "Failed":
        if "pull" in msg or "image" in msg:
            return "FailedPull", "image"
        if "createcontainerconfigerror" in msg or "secret" in msg or "configmap" in msg:
            return "CreateContainerConfigError", "config"
        return "Failed", "workload"
    if reason == "BackOff" and "pulling image" in msg:
        return "ImagePullBackOff", "image"
    return reason, REASON_CATEGORIES.get(reason, "other")


class EventsAnalyzer:
    def __init__(self, executor: KubectlExecutor):
        self.kubectl = executor

    def analyze(self, namespace: str | None = None) -> dict:
        result = self.kubectl.get_items("events", namespace)
        if not result.success:
            return {"error": result.to_dict(), "warnings": [], "summary": {}}

        groups: dict[tuple, dict] = {}
        for ev in result.data or []:
            if ev.get("type") != "Warning":
                continue
            raw_reason = ev.get("reason", "")
            message = ev.get("message") or ev.get("note") or ""
            reason, category = _categorize(raw_reason, message)
            obj = ev.get("involvedObject") or ev.get("regarding") or {}
            meta = ev.get("metadata") or {}
            key = (meta.get("namespace"), obj.get("kind"), obj.get("name"), reason)

            last_seen = (ev.get("lastTimestamp") or ev.get("eventTime")
                         or (ev.get("series") or {}).get("lastObservedTime") or meta.get("creationTimestamp"))
            count = ev.get("count") or (ev.get("series") or {}).get("count") or 1

            group = groups.setdefault(key, {
                "namespace": meta.get("namespace"),
                "object_kind": obj.get("kind"),
                "object_name": obj.get("name"),
                "reason": reason,
                "category": category,
                "count": 0,
                "message": "",
                "_last": "",
            })
            group["count"] += count
            if (last_seen or "") >= group["_last"]:
                group["_last"] = last_seen or ""
                group["message"] = truncate(message, 400)

        warnings = sorted(groups.values(), key=lambda g: g["_last"], reverse=True)
        for g in warnings:
            g["last_seen"] = human_age(age_seconds(g.pop("_last"))) + " ago"

        summary: dict[str, int] = {}
        reasons: dict[str, int] = {}
        for g in warnings:
            summary[g["category"]] = summary.get(g["category"], 0) + 1
            reasons[g["reason"]] = reasons.get(g["reason"], 0) + g["count"]

        return {
            "total_warning_groups": len(warnings),
            "summary": summary,
            "reason_counts": reasons,
            "warnings": warnings[:MAX_EVENT_GROUPS],
        }
