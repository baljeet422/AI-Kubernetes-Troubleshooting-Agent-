"""Problem categories the agent knows about (see README "Supported Kubernetes Problems")."""

CATEGORY_LABELS: dict[str, str] = {
    "missing_env": "Missing Environment Variable (CrashLoopBackOff)",
    "config_error": "Missing Secret / ConfigMap",
    "crash_loop": "CrashLoopBackOff",
    "image_pull": "ImagePullBackOff",
    "oom_killed": "OOMKilled",
    "pending": "Pending Pods",
    "resource_exhaustion": "Resource Exhaustion",
    "rollout_failure": "Deployment Rollout Failure",
    "selector_mismatch": "Service Selector Mismatch",
    "no_endpoints": "Service Has No Endpoints",
    "dns_failure": "DNS Resolution Problem",
    "probe_failure": "Readiness/Liveness Probe Failure",
    "connection_failure": "Networking / Connection Failure",
    "port_mismatch": "Service Port Mismatch",
    "storage": "Volume / Storage Failure",
    "healthy": "Healthy",
    "other": "Other",
}

# How clear-cut the evidence for each category usually is (used by the confidence engine).
CATEGORY_BASE_CONFIDENCE: dict[str, int] = {
    "missing_env": 85,
    "config_error": 88,
    "crash_loop": 55,
    "image_pull": 88,
    "oom_killed": 88,
    "pending": 60,
    "resource_exhaustion": 82,
    "rollout_failure": 65,
    "selector_mismatch": 86,
    "no_endpoints": 70,
    "dns_failure": 68,
    "probe_failure": 72,
    "connection_failure": 68,
    "port_mismatch": 60,
    "storage": 80,
    "other": 45,
}

# Higher = more urgent / more likely to be the primary root cause
CATEGORY_SEVERITY: dict[str, int] = {
    "oom_killed": 9,
    "image_pull": 9,
    "config_error": 9,
    "missing_env": 9,
    "crash_loop": 8,
    "resource_exhaustion": 8,
    "storage": 8,
    "pending": 7,
    "dns_failure": 7,
    "connection_failure": 7,
    "probe_failure": 7,
    "selector_mismatch": 7,
    "rollout_failure": 6,
    "no_endpoints": 5,
    "port_mismatch": 4,
    "other": 3,
}


def label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category.replace("_", " ").title())
