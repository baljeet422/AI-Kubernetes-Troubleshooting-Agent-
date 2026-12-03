"""Investigation Service - runs the Kubernetes Investigation Layer in order.

Check Pods -> Collect Logs -> Analyze Events -> Inspect Deployments -> Check Networking

Returns one structured evidence payload. Individual collectors may fail (for
example RBAC forbids reading events); the error is recorded in that section and
the investigation continues with the remaining evidence.
"""

import time

from loguru import logger

from app.core import errors
from app.kubernetes import cluster_manager
from app.kubernetes.deployment_inspector import DeploymentInspector
from app.kubernetes.events_analyzer import EventsAnalyzer
from app.kubernetes.kubectl import KubectlExecutor, kubeconfig_exists
from app.kubernetes.logs_collector import LogsCollector
from app.kubernetes.network_inspector import NetworkInspector
from app.kubernetes.pod_inspector import PodInspector
from app.services.progress import ProgressReporter


class InvestigationService:
    def __init__(self, context: str, namespace: str | None = None):
        self.context = context
        self.namespace = namespace or None
        self.kubectl = KubectlExecutor(context=context)

    # ---- pre-flight -----------------------------------------------------------

    def preflight(self) -> dict:
        """Fail fast with a friendly error when the cluster cannot be investigated."""
        exists, path = kubeconfig_exists()
        if not exists:
            raise errors.kubeconfig_missing(path)
        cluster_manager.validate_context(self.context)

        health = cluster_manager.check_context(self.context)
        if health["status"] == "unauthorized":
            raise errors.cluster_unauthorized(self.context)
        if health["status"] != "reachable":
            probe = self.kubectl.run(["version"])
            if probe.error_type == "not_installed":
                raise errors.kubectl_not_installed()
            raise errors.cluster_unreachable(self.context, health.get("error") or "")

        if self.namespace:
            ns = self.kubectl.run(["get", "namespace", self.namespace, "-o", "name"])
            if not ns.success and ns.error_type == "not_found":
                raise errors.AppError(
                    code="namespace_not_found",
                    title="Namespace not found",
                    message=f"Namespace '{self.namespace}' does not exist in cluster '{self.context}'.",
                    hints=["Pick 'All namespaces' or an existing namespace"],
                    http_status=404,
                )
        return health

    # ---- evidence collection ----------------------------------------------------

    def run(self, progress: ProgressReporter) -> dict:
        started = time.monotonic()
        cluster = self.preflight()
        logger.info("Investigating context={} namespace={}", self.context, self.namespace or "all")

        # 1. Pods
        progress.update("pods", "running")
        pod_inspector = PodInspector(self.kubectl)
        pods_raw_result = pod_inspector.fetch(self.namespace)
        raw_pods = pods_raw_result.data if pods_raw_result.success else None
        if raw_pods is None:
            pods = {"healthy": None, "error": pods_raw_result.to_dict(), "problematic_pods": []}
        else:
            pods = pod_inspector.inspect(self.namespace, raw_pods=raw_pods)
        progress.update("pods", "failed" if "error" in pods else "done", _pods_message(pods))

        # 2. Logs
        progress.update("logs", "running")
        logs = LogsCollector(self.kubectl).collect(pods.get("problematic_pods", []))
        progress.update("logs", "done", f"Read logs from {len(logs['pods'])} pod(s)")

        # 3. Events
        progress.update("events", "running")
        events = EventsAnalyzer(self.kubectl).analyze(self.namespace)
        progress.update("events", "failed" if "error" in events else "done",
                        f"{events.get('total_warning_groups', 0)} warning event group(s)")

        # 4. Deployments
        progress.update("deployments", "running")
        deployments = DeploymentInspector(self.kubectl).inspect(self.namespace)
        progress.update("deployments", "failed" if "error" in deployments else "done",
                        f"{deployments.get('unhealthy_count', 0)} unhealthy deployment(s)")

        # 5. Networking
        progress.update("network", "running")
        network = NetworkInspector(self.kubectl).inspect(self.namespace, raw_pods=raw_pods)
        progress.update("network", "failed" if "error" in network else "done",
                        f"{len(network.get('service_issues', []))} service issue(s)")

        collection_errors = [
            {"section": name, **section["error"]}
            for name, section in (("pods", pods), ("events", events),
                                  ("deployments", deployments), ("network", network))
            if isinstance(section.get("error"), dict)
        ]

        return {
            "cluster": {
                "context": self.context,
                "namespace": self.namespace or "all",
                "server_version": cluster.get("server_version"),
            },
            "pods": pods,
            "logs": logs,
            "events": events,
            "deployments": deployments,
            "network": network,
            "collection_errors": collection_errors,
            "duration_ms": int((time.monotonic() - started) * 1000),
        }


def _pods_message(pods: dict) -> str:
    if "error" in pods:
        return "Could not list pods"
    return f"{pods.get('problematic_count', 0)} unhealthy of {pods.get('total_pods', 0)} pod(s)"
