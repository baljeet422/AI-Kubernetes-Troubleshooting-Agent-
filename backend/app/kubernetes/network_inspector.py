"""Network Inspector - services, selectors, endpoints and cluster DNS health.

Checks:
- service selector matches at least one pod (selector mismatch)
- matching pods are ready, so the service has endpoints (missing endpoints)
- targetPort exists on the selected pods
- CoreDNS / kube-dns pods are healthy (DNS issues)
"""

from difflib import SequenceMatcher

from app.kubernetes.kubectl import KubectlExecutor
from app.kubernetes.utils import selector_matches

MAX_SERVICE_ISSUES = 20


class NetworkInspector:
    def __init__(self, executor: KubectlExecutor):
        self.kubectl = executor

    def inspect(self, namespace: str | None = None, raw_pods: list | None = None) -> dict:
        svc_result = self.kubectl.get_items("services", namespace)
        if not svc_result.success:
            return {"healthy": None, "error": svc_result.to_dict(), "service_issues": []}

        if raw_pods is None:
            pods_result = self.kubectl.get_items("pods", namespace)
            raw_pods = pods_result.data if pods_result.success else []

        ready_endpoints = self._ready_endpoint_counts(namespace)
        services = svc_result.data or []

        issues = []
        for svc in services:
            issue = self._check_service(svc, raw_pods or [], ready_endpoints)
            if issue:
                issues.append(issue)

        dns = self._check_dns()
        healthy = not issues and dns.get("healthy") is not False
        return {
            "healthy": healthy,
            "total_services": len(services),
            "service_issues": issues[:MAX_SERVICE_ISSUES],
            "dns": dns,
        }

    # ------------------------------------------------------------------

    def _ready_endpoint_counts(self, namespace: str | None) -> dict[tuple, int] | None:
        """(namespace, service) -> number of ready endpoint addresses, using EndpointSlices."""
        result = self.kubectl.get_items("endpointslices", namespace)
        if not result.success:
            return None
        counts: dict[tuple, int] = {}
        for sl in result.data or []:
            meta = sl.get("metadata") or {}
            svc = (meta.get("labels") or {}).get("kubernetes.io/service-name")
            if not svc:
                continue
            key = (meta.get("namespace"), svc)
            ready = sum(
                1 for ep in sl.get("endpoints") or []
                if (ep.get("conditions") or {}).get("ready", True)
            )
            counts[key] = counts.get(key, 0) + ready
        return counts

    @staticmethod
    def _check_service(svc: dict, pods: list[dict], ready_endpoints: dict | None) -> dict | None:
        meta = svc.get("metadata") or {}
        spec = svc.get("spec") or {}
        name, ns = meta.get("name"), meta.get("namespace")
        selector = spec.get("selector") or {}

        # Services without selectors (ExternalName, manual endpoints) are not checked
        if not selector or spec.get("type") == "ExternalName":
            return None

        ns_pods = [p for p in pods if (p.get("metadata") or {}).get("namespace") == ns
                   and (p.get("status") or {}).get("phase") != "Succeeded"]
        matching = [p for p in ns_pods if selector_matches(selector, (p.get("metadata") or {}).get("labels") or {})]

        base = {
            "service": name,
            "namespace": ns,
            "type": spec.get("type"),
            "selector": selector,
            "ports": [
                {"port": p.get("port"), "target_port": p.get("targetPort"), "protocol": p.get("protocol")}
                for p in spec.get("ports") or []
            ],
        }

        if not matching:
            return {
                **base,
                "issue": "selector_mismatch",
                "message": f"Service selector {selector} matches no pods in namespace '{ns}'",
                "similar_pods": _similar_pods(selector, ns_pods),
            }

        ready_count = None
        if ready_endpoints is not None:
            ready_count = ready_endpoints.get((ns, name), 0)
        else:
            ready_count = sum(1 for p in matching if _pod_ready(p))
        if ready_count == 0:
            return {
                **base,
                "issue": "no_ready_endpoints",
                "message": f"{len(matching)} pod(s) match the selector but none are Ready, so the service has no endpoints",
                "matching_pods": [(p.get("metadata") or {}).get("name") for p in matching][:5],
            }

        port_problem = _target_port_problem(spec.get("ports") or [], matching)
        if port_problem:
            return {**base, "issue": "target_port_mismatch", "message": port_problem}
        return None

    def _check_dns(self) -> dict:
        result = self.kubectl.get_items("pods", "kube-system", selector="k8s-app=kube-dns")
        if not result.success:
            return {"healthy": None, "error": result.error_message}
        pods = result.data or []
        if not pods:
            return {"healthy": None, "message": "No kube-dns/CoreDNS pods found (cluster may use a different DNS)"}
        unhealthy = [
            {"name": p["metadata"]["name"], "phase": (p.get("status") or {}).get("phase")}
            for p in pods if not _pod_ready(p)
        ]
        return {
            "healthy": not unhealthy,
            "dns_pods": len(pods),
            "unhealthy_dns_pods": unhealthy,
        }


def _pod_ready(pod: dict) -> bool:
    for c in (pod.get("status") or {}).get("conditions") or []:
        if c.get("type") == "Ready":
            return c.get("status") == "True"
    return False


def _similar_pods(selector: dict, pods: list[dict]) -> list[dict]:
    """Pods that share a selector key but with a different value - the likely intended targets."""
    similar = []
    for p in pods:
        labels = (p.get("metadata") or {}).get("labels") or {}
        shared = [k for k in selector if k in labels]
        if shared:
            score = sum(SequenceMatcher(None, str(selector[k]), str(labels[k])).ratio() for k in shared)
            similar.append({
                "_score": score,
                "pod": p["metadata"]["name"],
                "labels": {k: labels[k] for k in labels if not k.startswith("pod-template-hash")},
                "mismatched_keys": {k: {"service_wants": selector[k], "pod_has": labels[k]}
                                    for k in shared if labels[k] != selector[k]},
                "missing_keys": [k for k in selector if k not in labels],
            })
    # Most similar label values first: `app=api` vs pod `app=api-v2` beats `app=web`
    similar.sort(key=lambda s: s["_score"], reverse=True)
    for s in similar:
        s.pop("_score")
    # Deduplicate replicas of the same workload (same labels)
    unique, seen = [], set()
    for s in similar:
        key = tuple(sorted(s["labels"].items()))
        if key not in seen:
            seen.add(key)
            unique.append(s)
    return unique[:5]


def _target_port_problem(ports: list[dict], pods: list[dict]) -> str | None:
    container_ports = set()
    named_ports = set()
    declares_ports = False
    for p in pods:
        for c in (p.get("spec") or {}).get("containers") or []:
            for cp in c.get("ports") or []:
                declares_ports = True
                container_ports.add(cp.get("containerPort"))
                if cp.get("name"):
                    named_ports.add(cp["name"])
    if not declares_ports:
        return None  # pods don't declare ports, can't validate

    for sp in ports:
        target = sp.get("targetPort", sp.get("port"))
        if isinstance(target, str) and target not in named_ports:
            return f"Service targetPort '{target}' is not a named port on the selected pods ({sorted(named_ports)})"
        if isinstance(target, int) and target not in container_ports:
            return (f"Service targetPort {target} is not exposed by the selected pods "
                    f"(container ports: {sorted(x for x in container_ports if x)})")
    return None
