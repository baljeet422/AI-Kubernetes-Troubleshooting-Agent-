"""Kubectl Executor - a small, safe wrapper around the kubectl CLI.

Safety rules:
- Commands are passed as an argument list (never through a shell), so values
  such as pod names cannot inject extra shell commands.
- Only read-only kubectl verbs are allowed.
- Every call has a timeout.
"""

import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger

from app.core.config import settings

# The investigation layer only ever reads from the cluster.
READ_ONLY_VERBS = {"get", "describe", "logs", "version", "config", "top", "cluster-info", "auth"}

# stderr fragments used to classify kubectl failures
_UNREACHABLE_MARKERS = (
    "unable to connect to the server",
    "connection refused",
    "no such host",
    "i/o timeout",
    "dial tcp",
    "context deadline exceeded",
    "tls handshake timeout",
    "couldn't get current server api group list",
    "no route to host",
    "server is currently unable to handle the request",
)
_UNAUTHORIZED_MARKERS = (
    "unauthorized",
    "you must be logged in",
    "token has expired",
    "provide credentials",
    "getting credentials",
    "exec plugin",
)


@dataclass
class KubectlResult:
    command: list[str]
    success: bool
    stdout: str = ""
    stderr: str = ""
    return_code: int | None = None
    duration_ms: int = 0
    # one of: none, not_installed, timeout, unreachable, unauthorized, forbidden,
    #         not_found, invalid_context, kubeconfig_missing, failed
    error_type: str = "none"
    data: dict | list | None = field(default=None, repr=False)

    @property
    def error_message(self) -> str:
        if self.success:
            return ""
        text = (self.stderr or self.stdout or "").strip()
        # keep the first meaningful line, kubectl errors can be very long
        first_line = next((ln for ln in text.splitlines() if ln.strip()), "")
        return first_line[:400] or self.error_type

    def to_dict(self) -> dict:
        return {
            "command": " ".join(self.command),
            "success": self.success,
            "error_type": self.error_type,
            "error": self.error_message,
            "duration_ms": self.duration_ms,
        }


def resolve_kubeconfig_path() -> str | None:
    """Return the kubeconfig file kubectl will use, or None for kubectl defaults."""
    if settings.kubeconfig_path.strip():
        return os.path.expanduser(settings.kubeconfig_path.strip())
    return None


def kubeconfig_exists() -> tuple[bool, str]:
    """Check that a kubeconfig is available. Returns (exists, path_description)."""
    explicit = resolve_kubeconfig_path()
    if explicit:
        return Path(explicit).is_file(), explicit
    env_value = os.environ.get("KUBECONFIG", "")
    if env_value:
        paths = [p for p in env_value.split(os.pathsep) if p]
        return any(Path(p).is_file() for p in paths), env_value
    default = Path.home() / ".kube" / "config"
    return default.is_file(), str(default)


def _classify_error(stderr: str) -> str:
    text = stderr.lower()
    if "context" in text and ("does not exist" in text or "not found" in text) and "error: context" in text:
        return "invalid_context"
    if "forbidden" in text:
        return "forbidden"
    if any(marker in text for marker in _UNAUTHORIZED_MARKERS):
        return "unauthorized"
    if any(marker in text for marker in _UNREACHABLE_MARKERS):
        return "unreachable"
    if "notfound" in text or "not found" in text:
        return "not_found"
    return "failed"


class KubectlExecutor:
    """Runs kubectl commands against one kubeconfig context."""

    def __init__(self, context: str | None = None, timeout: int | None = None, kubeconfig: str | None = None):
        self.context = context
        self.timeout = timeout or settings.kubectl_timeout_seconds
        # `kubeconfig` lets callers work on a specific file (used when adding clusters)
        self.kubeconfig = kubeconfig or resolve_kubeconfig_path()

    def _base_command(self) -> list[str]:
        cmd = [settings.kubectl_binary]
        if self.kubeconfig:
            cmd += ["--kubeconfig", self.kubeconfig]
        if self.context:
            cmd += ["--context", self.context]
        return cmd

    def run(self, args: list[str], timeout: int | None = None) -> KubectlResult:
        if not args or args[0] not in READ_ONLY_VERBS:
            raise ValueError(f"kubectl verb not allowed: {args[:1]}")

        timeout = timeout or self.timeout
        command = self._base_command() + args
        # Shorter display version for logs/payloads (no kubeconfig path)
        display = ["kubectl"] + (["--context", self.context] if self.context else []) + args
        started = time.monotonic()

        try:
            proc = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            logger.error("kubectl binary not found: {}", settings.kubectl_binary)
            return KubectlResult(display, False, error_type="not_installed",
                                 stderr="kubectl is not installed or not on PATH")
        except subprocess.TimeoutExpired:
            logger.warning("kubectl timed out after {}s: {}", timeout, " ".join(display))
            return KubectlResult(display, False, error_type="timeout",
                                 stderr=f"kubectl timed out after {timeout}s",
                                 duration_ms=int((time.monotonic() - started) * 1000))

        duration_ms = int((time.monotonic() - started) * 1000)
        success = proc.returncode == 0
        result = KubectlResult(
            command=display,
            success=success,
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
            return_code=proc.returncode,
            duration_ms=duration_ms,
            error_type="none" if success else _classify_error(proc.stderr or proc.stdout or ""),
        )
        if success:
            logger.debug("kubectl ok ({} ms): {}", duration_ms, " ".join(display))
        else:
            logger.warning("kubectl failed [{}] ({} ms): {} -> {}",
                           result.error_type, duration_ms, " ".join(display), result.error_message)
        return result

    def run_json(self, args: list[str], timeout: int | None = None) -> KubectlResult:
        """Run a kubectl command with `-o json` and parse the output into result.data."""
        result = self.run(args + ["-o", "json"], timeout=timeout)
        if result.success:
            try:
                result.data = json.loads(result.stdout or "{}")
            except json.JSONDecodeError:
                result.success = False
                result.error_type = "failed"
                result.stderr = "kubectl returned output that is not valid JSON"
        return result

    def get_items(self, resource: str, namespace: str | None = None,
                  selector: str | None = None) -> KubectlResult:
        """`kubectl get <resource> [-n ns | -A] -o json` and return result.data = list of items."""
        args = ["get", resource]
        args += ["-n", namespace] if namespace else ["-A"]
        if selector:
            args += ["-l", selector]
        result = self.run_json(args)
        if result.success and isinstance(result.data, dict):
            result.data = result.data.get("items", [])
        return result
