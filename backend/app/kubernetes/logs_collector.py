"""Logs Collector - reads logs of failing pods and keeps only the useful lines.

Focus: exceptions, connection failures, missing env vars, image failures,
startup errors, DNS failures, OOM. Output is intentionally small.
"""

import re

from app.kubernetes.kubectl import KubectlExecutor
from app.kubernetes.utils import redact, truncate

TAIL_LINES = 200
MAX_PODS = 8
MAX_RELEVANT_LINES = 25
LAST_LINES = 8

# Pods in these states never started a container, so there are no logs to read
NO_LOG_STATES = {"ImagePullBackOff", "ErrImagePull", "InvalidImageName", "Pending",
                 "ContainerCreating", "CreateContainerConfigError"}

PATTERNS: dict[str, re.Pattern] = {
    "missing_env": re.compile(
        r"(environment variable|env var|\benv\b).{0,60}(missing|not set|not defined|required|undefined|empty)"
        r"|(missing|required|undefined).{0,40}(environment variable|env var)"
        r"|(?-i:\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b) (is )?(not set|missing|required|undefined)"
        r"|(?-i:KeyError: '[A-Z][A-Z0-9_]+')",
        re.IGNORECASE,
    ),
    "connection_failure": re.compile(
        r"connection refused|could not connect|failed to connect|connection (reset|timed out|timeout)"
        r"|ECONNREFUSED|ETIMEDOUT|unable to connect|no route to host|dial tcp",
        re.IGNORECASE,
    ),
    "dns_failure": re.compile(
        r"no such host|name or service not known|temporary failure in name resolution"
        r"|could not resolve|getaddrinfo|ENOTFOUND|NXDOMAIN|server misbehaving",
        re.IGNORECASE,
    ),
    "exception": re.compile(
        r"traceback|exception|\bpanic\b|fatal|segmentation fault|stack trace|uncaught|unhandled",
        re.IGNORECASE,
    ),
    "startup_error": re.compile(
        r"failed to start|startup failed|cannot start|exited with|exec format error"
        r"|no such file or directory|permission denied|address already in use|bind:|exec: ",
        re.IGNORECASE,
    ),
    "oom": re.compile(r"out of memory|OOM|cannot allocate memory|heap out of memory|MemoryError", re.IGNORECASE),
    "image_failure": re.compile(r"pull access denied|manifest unknown|image not found|ErrImagePull", re.IGNORECASE),
    "error": re.compile(r"\berror\b|\bERR\b|\bfailed\b|\bfailure\b|\bcritical\b", re.IGNORECASE),
}


# kubelet returns this text (with exit code 0) when the requested container's log
# file is already gone, e.g. the previous instance was garbage-collected.
_PLACEHOLDER = re.compile(r"^unable to retrieve container logs for \S+://\S+$")


def _is_placeholder(line: str) -> bool:
    return bool(_PLACEHOLDER.match(line.strip()))


class LogsCollector:
    def __init__(self, executor: KubectlExecutor):
        self.kubectl = executor

    def collect(self, problematic_pods: list[dict]) -> dict:
        pods_logs = []
        skipped = []
        for pod in problematic_pods:
            if len(pods_logs) >= MAX_PODS:
                skipped.append(pod["name"])
                continue
            if pod["status"] in NO_LOG_STATES:
                continue
            pods_logs.append(self._collect_pod(pod))

        categories: dict[str, int] = {}
        for entry in pods_logs:
            for container in entry["containers"]:
                for cat in container["categories"]:
                    categories[cat] = categories.get(cat, 0) + 1

        return {
            "pods": pods_logs,
            "detected_categories": categories,
            "skipped_pods": skipped,
        }

    def _collect_pod(self, pod: dict) -> dict:
        containers = []
        for c in pod.get("containers") or []:
            if c["state"] == "running" and c["ready"] and c["restart_count"] == 0:
                continue  # healthy sidecar, skip
            containers.append(self._collect_container(pod, c))
        return {"pod": pod["name"], "namespace": pod["namespace"], "containers": containers}

    def _collect_container(self, pod: dict, container: dict) -> dict:
        base = ["logs", pod["name"], "-n", pod["namespace"], "-c", container["name"], f"--tail={TAIL_LINES}"]

        # For restarting containers the *previous* run holds the crash reason
        sources = []
        if container["restart_count"] > 0:
            sources.append(("previous", base + ["--previous"]))
        sources.append(("current", base))

        lines: list[str] = []
        used_source, error = None, None
        for source_name, args in sources:
            result = self.kubectl.run(args)
            output = [ln for ln in result.stdout.splitlines() if not _is_placeholder(ln)] if result.success else []
            if any(ln.strip() for ln in output):
                lines = output
                used_source = source_name
                break
            if not result.success:
                error = result.error_message

        relevant, categories = self._filter(lines)
        return {
            "container": container["name"],
            "source": used_source,
            "total_lines_read": len(lines),
            "categories": sorted(categories),
            "relevant_lines": relevant,
            "last_lines": [truncate(redact(ln), 300) for ln in lines[-LAST_LINES:]],
            "error": None if lines else (error or "no log output"),
        }

    @staticmethod
    def _filter(lines: list[str]) -> tuple[list[str], set[str]]:
        relevant: list[str] = []
        categories: set[str] = set()
        seen: set[str] = set()
        for line in lines:
            matched = [name for name, pattern in PATTERNS.items() if pattern.search(line)]
            if not matched:
                continue
            categories.update(m for m in matched if m != "error")
            clean = truncate(redact(line), 300)
            key = re.sub(r"\d+", "#", clean)  # dedupe lines that only differ by numbers/timestamps
            if key in seen:
                continue
            seen.add(key)
            relevant.append(clean)
        if relevant and not categories:
            categories.add("error")
        return relevant[-MAX_RELEVANT_LINES:], categories
