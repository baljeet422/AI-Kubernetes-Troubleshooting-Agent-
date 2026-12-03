"""Pod Inspector - finds unhealthy pods and explains why they are unhealthy.

Detects: CrashLoopBackOff, ImagePullBackOff / ErrImagePull, Pending, Error,
OOMKilled, stuck ContainerCreating, config errors and readiness failures.
"""

from app.kubernetes.kubectl import KubectlExecutor, KubectlResult
from app.kubernetes.utils import age_seconds, human_age, owner_of, truncate

# Waiting reasons that always mean the container is broken
BAD_WAITING_REASONS = {
    "CrashLoopBackOff",
    "ImagePullBackOff",
    "ErrImagePull",
    "InvalidImageName",
    "CreateContainerConfigError",
    "CreateContainerError",
    "RunContainerError",
    "ErrImageNeverPull",
    "PreCreateHookError",
    "PostStartHookError",
}
# Order used to choose the single "headline" status of a pod
STATUS_PRIORITY = [
    "OOMKilled",
    "ImagePullBackOff",
    "ErrImagePull",
    "InvalidImageName",
    "CreateContainerConfigError",
    "CreateContainerError",
    "CrashLoopBackOff",
    "RunContainerError",
    "Error",
    "Evicted",
    "Failed",
    "Pending",
    "ContainerCreating",
    "NotReady",
]

STUCK_CREATING_SECONDS = 120   # ContainerCreating longer than this is "stuck"
NOT_READY_GRACE_SECONDS = 90   # Running but not Ready longer than this is a problem
MAX_PROBLEM_PODS = 25


class PodInspector:
    def __init__(self, executor: KubectlExecutor):
        self.kubectl = executor

    def fetch(self, namespace: str | None) -> KubectlResult:
        return self.kubectl.get_items("pods", namespace)

    def inspect(self, namespace: str | None = None, raw_pods: list | None = None) -> dict:
        if raw_pods is None:
            result = self.fetch(namespace)
            if not result.success:
                return {"healthy": None, "error": result.to_dict(), "problematic_pods": []}
            raw_pods = result.data or []

        problems = []
        running = 0
        for pod in raw_pods:
            analysis = self._analyze_pod(pod)
            if analysis is None:
                running += 1
            else:
                problems.append(analysis)

        problems.sort(key=lambda p: (STATUS_PRIORITY.index(p["status"])
                                     if p["status"] in STATUS_PRIORITY else 99, -p["restarts"]))
        return {
            "healthy": not problems,
            "total_pods": len(raw_pods),
            "healthy_pods": running,
            "problematic_count": len(problems),
            "problematic_pods": problems[:MAX_PROBLEM_PODS],
            "status_counts": _count_by(problems, "status"),
        }

    # ------------------------------------------------------------------

    def _analyze_pod(self, pod: dict) -> dict | None:
        """Return a problem description, or None when the pod is healthy."""
        meta = pod.get("metadata") or {}
        spec = pod.get("spec") or {}
        status = pod.get("status") or {}
        phase = status.get("phase", "Unknown")
        age = age_seconds(meta.get("creationTimestamp"))

        if phase == "Succeeded":
            return None  # finished Job pods are fine

        container_statuses = (status.get("initContainerStatuses") or []) + (status.get("containerStatuses") or [])
        containers = [self._container_info(cs) for cs in container_statuses]
        restarts = sum(c["restart_count"] for c in containers)

        found: list[str] = []
        reason, message = "", ""

        for c in containers:
            if c["state"] == "waiting" and c["reason"] in BAD_WAITING_REASONS:
                found.append(c["reason"])
                reason, message = c["reason"], c["message"]
            if c["last_termination_reason"] == "OOMKilled" or c["reason"] == "OOMKilled":
                found.append("OOMKilled")
                reason = "OOMKilled"
                message = message or f"Container '{c['name']}' exceeded its memory limit"
            if c["state"] == "terminated" and c["reason"] == "Error" and phase != "Succeeded":
                found.append("Error")
                reason, message = reason or "Error", message or c["message"]
            if (c["state"] == "waiting" and c["reason"] == "ContainerCreating"
                    and age is not None and age > STUCK_CREATING_SECONDS):
                found.append("ContainerCreating")
                reason = reason or "ContainerCreating"
                message = message or f"Stuck in ContainerCreating for {human_age(age)}"

        if phase == "Pending" and not found:
            sched = next((c for c in status.get("conditions") or [] if c.get("type") == "PodScheduled"), {})
            if sched.get("status") == "False":
                found.append("Pending")
                reason = sched.get("reason", "Unschedulable")
                message = sched.get("message", "")
            elif age is not None and age > STUCK_CREATING_SECONDS:
                found.append("Pending")
                reason = reason or "Pending"

        if phase == "Failed":
            pod_reason = status.get("reason", "")
            found.append("Evicted" if pod_reason == "Evicted" else "Failed")
            reason = pod_reason or reason or "Failed"
            message = status.get("message", "") or message

        if phase == "Running" and not found:
            not_ready = [c for c in containers if not c["ready"] and c["state"] == "running"]
            ready_cond = next((c for c in status.get("conditions") or [] if c.get("type") == "Ready"), {})
            since = age_seconds(ready_cond.get("lastTransitionTime"))
            if not_ready and ready_cond.get("status") == "False" and (since or 0) > NOT_READY_GRACE_SECONDS:
                found.append("NotReady")
                reason = "ContainersNotReady"
                message = f"Containers not ready: {', '.join(c['name'] for c in not_ready)} (readiness probe failing?)"

        if not found:
            return None

        headline = min(found, key=lambda s: STATUS_PRIORITY.index(s) if s in STATUS_PRIORITY else 99)
        # A pod in CrashLoopBackOff because of OOM is reported as OOMKilled - that is the real cause.
        return {
            "name": meta.get("name"),
            "namespace": meta.get("namespace"),
            "status": headline,
            "detected_states": sorted(set(found)),
            "phase": phase,
            "reason": reason,
            "message": truncate(message or "", 500),
            "restarts": restarts,
            "age": human_age(age),
            "node": spec.get("nodeName"),
            "owner": owner_of(meta),
            "labels": meta.get("labels") or {},
            "containers": containers,
            "container_specs": [self._container_spec(c) for c in spec.get("containers") or []],
        }

    @staticmethod
    def _container_info(cs: dict) -> dict:
        state = cs.get("state") or {}
        state_name = next(iter(state.keys()), "unknown")
        details = state.get(state_name) or {}
        last_term = (cs.get("lastState") or {}).get("terminated") or {}
        return {
            "name": cs.get("name"),
            "image": cs.get("image"),
            "ready": bool(cs.get("ready")),
            "restart_count": cs.get("restartCount", 0),
            "state": state_name,
            "reason": details.get("reason", ""),
            "message": truncate(details.get("message", "") or "", 400),
            "exit_code": details.get("exitCode"),
            "last_termination_reason": last_term.get("reason", ""),
            "last_exit_code": last_term.get("exitCode"),
        }

    @staticmethod
    def _container_spec(container: dict) -> dict:
        """Spec details useful for diagnosis. Env VALUES are never included, only names/sources."""
        env = []
        for e in container.get("env") or []:
            source = "value"
            value_from = e.get("valueFrom") or {}
            if "secretKeyRef" in value_from:
                ref = value_from["secretKeyRef"]
                source = f"secret:{ref.get('name')}/{ref.get('key')}"
            elif "configMapKeyRef" in value_from:
                ref = value_from["configMapKeyRef"]
                source = f"configmap:{ref.get('name')}/{ref.get('key')}"
            elif value_from:
                source = "fieldRef"
            env.append({"name": e.get("name"), "source": source})

        env_from = []
        for ef in container.get("envFrom") or []:
            if "secretRef" in ef:
                env_from.append(f"secret:{ef['secretRef'].get('name')}")
            if "configMapRef" in ef:
                env_from.append(f"configmap:{ef['configMapRef'].get('name')}")

        def probe(p: dict | None) -> dict | None:
            if not p:
                return None
            kind = next((k for k in ("httpGet", "tcpSocket", "exec", "grpc") if k in p), "unknown")
            target = p.get(kind) or {}
            return {
                "type": kind,
                "path": target.get("path"),
                "port": target.get("port"),
                "initial_delay_seconds": p.get("initialDelaySeconds", 0),
                "period_seconds": p.get("periodSeconds", 10),
                "failure_threshold": p.get("failureThreshold", 3),
            }

        return {
            "name": container.get("name"),
            "image": container.get("image"),
            "resources": container.get("resources") or {},
            "ports": [p.get("containerPort") for p in container.get("ports") or []],
            "env": env,
            "env_from": env_from,
            "liveness_probe": probe(container.get("livenessProbe")),
            "readiness_probe": probe(container.get("readinessProbe")),
            "command": container.get("command"),
        }


def _count_by(items: list[dict], key: str) -> dict:
    counts: dict[str, int] = {}
    for item in items:
        counts[item[key]] = counts.get(item[key], 0) + 1
    return counts
