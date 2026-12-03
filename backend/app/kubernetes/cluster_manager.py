"""Cluster Manager - lists every cluster (context) in the kubeconfig and checks reachability."""

from concurrent.futures import ThreadPoolExecutor

from loguru import logger

from app.core import errors
from app.kubernetes.kubectl import KubectlExecutor, kubeconfig_exists


def list_contexts() -> dict:
    """Return all kubeconfig contexts with their cluster server URL.

    Uses `kubectl config view -o json` (no cluster connection needed).
    """
    exists, path = kubeconfig_exists()
    if not exists:
        raise errors.kubeconfig_missing(path)

    result = KubectlExecutor().run_json(["config", "view"])
    if result.error_type == "not_installed":
        raise errors.kubectl_not_installed()
    if not result.success or not isinstance(result.data, dict):
        raise errors.AppError(
            code="kubeconfig_invalid",
            title="Could not read kubeconfig",
            message=result.error_message or "kubectl config view failed",
            hints=["Validate the file with: kubectl config view"],
            http_status=503,
        )

    config = result.data
    servers = {
        c.get("name"): (c.get("cluster") or {}).get("server", "")
        for c in config.get("clusters") or []
    }
    current = config.get("current-context") or ""

    clusters = []
    for ctx in config.get("contexts") or []:
        name = ctx.get("name", "")
        details = ctx.get("context") or {}
        cluster_name = details.get("cluster", "")
        clusters.append({
            "name": name,
            "cluster": cluster_name,
            "user": details.get("user", ""),
            "namespace": details.get("namespace") or "default",
            "server": servers.get(cluster_name, ""),
            "is_current": name == current,
        })

    clusters.sort(key=lambda c: (not c["is_current"], c["name"].lower()))
    return {"kubeconfig": path, "current_context": current, "clusters": clusters}


def context_names() -> set[str]:
    return {c["name"] for c in list_contexts()["clusters"]}


def validate_context(context: str) -> None:
    """Only allow contexts that really exist in the kubeconfig."""
    if context not in context_names():
        raise errors.unknown_context(context)


def check_context(context: str, timeout: int = 6) -> dict:
    """Probe one context with `kubectl version` and report reachability."""
    executor = KubectlExecutor(context=context, timeout=timeout + 2)
    result = executor.run_json(["version", f"--request-timeout={timeout}s"])
    server_version = None
    if isinstance(result.data, dict):
        server_version = (result.data.get("serverVersion") or {}).get("gitVersion")

    reachable = result.success and bool(server_version)
    status = "reachable" if reachable else (
        "unauthorized" if result.error_type == "unauthorized" else "unreachable"
    )
    return {
        "name": context,
        "status": status,
        "server_version": server_version,
        "error": None if reachable else result.error_message,
    }


def check_all_contexts() -> list[dict]:
    names = [c["name"] for c in list_contexts()["clusters"]]
    if not names:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        results = list(pool.map(check_context, names))
    logger.info("Cluster health: {}", {r["name"]: r["status"] for r in results})
    return results


def list_namespaces(context: str) -> list[str]:
    result = KubectlExecutor(context=context).run(
        ["get", "namespaces", "-o", "jsonpath={.items[*].metadata.name}"]
    )
    if not result.success:
        if result.error_type in ("unreachable", "timeout"):
            raise errors.cluster_unreachable(context, result.error_message)
        if result.error_type == "unauthorized":
            raise errors.cluster_unauthorized(context)
        return []
    return sorted(result.stdout.split())
