"""Deployment Inspector - checks replicas, rollout progress and deployment conditions."""

from app.kubernetes.kubectl import KubectlExecutor
from app.kubernetes.utils import truncate


class DeploymentInspector:
    def __init__(self, executor: KubectlExecutor):
        self.kubectl = executor

    def inspect(self, namespace: str | None = None) -> dict:
        result = self.kubectl.get_items("deployments", namespace)
        if not result.success:
            return {"healthy": None, "error": result.to_dict(), "unhealthy_deployments": []}

        unhealthy = []
        for dep in result.data or []:
            info = self._analyze(dep)
            if info["issues"]:
                unhealthy.append(info)

        return {
            "healthy": not unhealthy,
            "total_deployments": len(result.data or []),
            "unhealthy_count": len(unhealthy),
            "unhealthy_deployments": unhealthy,
        }

    @staticmethod
    def _analyze(dep: dict) -> dict:
        meta = dep.get("metadata") or {}
        spec = dep.get("spec") or {}
        status = dep.get("status") or {}

        desired = spec.get("replicas", 1)
        ready = status.get("readyReplicas", 0)
        available = status.get("availableReplicas", 0)
        updated = status.get("updatedReplicas", 0)
        unavailable = status.get("unavailableReplicas", 0)

        conditions = [
            {
                "type": c.get("type"),
                "status": c.get("status"),
                "reason": c.get("reason"),
                "message": truncate(c.get("message", "") or "", 300),
            }
            for c in status.get("conditions") or []
        ]

        issues = []
        if desired and available < desired:
            issues.append(f"Only {available}/{desired} replicas available")
        if spec.get("paused"):
            issues.append("Rollout is paused")
        for c in conditions:
            if c["type"] == "Progressing" and c["reason"] == "ProgressDeadlineExceeded":
                issues.append("Rollout failed: ProgressDeadlineExceeded")
            if c["type"] == "ReplicaFailure" and c["status"] == "True":
                issues.append(f"ReplicaFailure: {c['message']}")
            if c["type"] == "Available" and c["status"] == "False" and desired:
                if not any(i.startswith("Only") for i in issues):
                    issues.append("Deployment is not Available")
        if desired and updated < desired and status.get("observedGeneration", 0) >= meta.get("generation", 0):
            issues.append(f"Rollout incomplete: {updated}/{desired} replicas updated")

        template = (spec.get("template") or {}).get("spec") or {}
        return {
            "name": meta.get("name"),
            "namespace": meta.get("namespace"),
            "desired_replicas": desired,
            "ready_replicas": ready,
            "available_replicas": available,
            "unavailable_replicas": unavailable,
            "updated_replicas": updated,
            "selector": (spec.get("selector") or {}).get("matchLabels") or {},
            "images": [c.get("image") for c in template.get("containers") or []],
            "strategy": (spec.get("strategy") or {}).get("type"),
            "conditions": conditions,
            "issues": issues,
        }
