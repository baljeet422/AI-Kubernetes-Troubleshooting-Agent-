"""Where a cluster can come from, what to ask the user, and which command adds it.

Every provider produces a *fragment*: a small kubeconfig describing the new cluster(s).
The caller merges it into the real kubeconfig (see kubeconfig_store.py).

Safety rules:
- Commands are run as argument lists, never through a shell.
- Every value is checked against a strict pattern first. Patterns never allow a leading '-'
  or shell characters, so a value cannot turn into another option or command.
- Secrets (tokens, pasted kubeconfigs) are written to a private temp file or built in memory.
  They are never put on a command line and never logged.
"""

import base64
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from loguru import logger

from app.core import errors
from app.core.config import settings
from app.kubernetes import kubeconfig_store as store
from app.kubernetes.utils import redact, truncate

MAX_KUBECONFIG_CHARS = 512_000
MAX_PEM_CHARS = 100_000
MAX_TOKEN_CHARS = 8192


# ---------------------------------------------------------------------------
# Specs
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FieldSpec:
    name: str
    label: str
    type: str = "text"  # text | password | textarea | checkbox
    required: bool = True
    placeholder: str = ""
    help: str = ""
    default: str | bool | None = None
    pattern: str | None = None  # full-match regex for text fields
    problem: str = "contains characters that are not allowed"
    max_len: int = 128
    allow_upload: bool = False

    def public(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "type": self.type,
            "required": self.required,
            "placeholder": self.placeholder,
            "help": self.help,
            "default": self.default,
            "allow_upload": self.allow_upload,
        }


@dataclass
class Fragment:
    config: dict
    command: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    group: str
    description: str
    fields: tuple[FieldSpec, ...]
    command_template: str = ""
    cli: str | None = None
    install_hint: str = ""
    asks_display_name: bool = True


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

ALIAS_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,62}")
PEM_RE = re.compile(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----")
TOKEN_RE = re.compile(r"[A-Za-z0-9._~+/=-]+")


def clean_alias(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if not ALIAS_RE.fullmatch(value):
        raise errors.invalid_field(
            "Display name",
            "use letters, numbers, dots, dashes or underscores (start with a letter or number, max 63 characters)",
        )
    return value


def clean_values(spec: ProviderSpec, raw: dict) -> dict:
    out: dict = {}
    for f in spec.fields:
        value = raw.get(f.name)
        if f.type == "checkbox":
            out[f.name] = value is True or str(value).lower() == "true"
            continue
        text = "" if value is None else str(value).strip()
        if not text:
            if f.required:
                raise errors.invalid_field(f.label, "this field is required")
            out[f.name] = ""
            continue
        if len(text) > f.max_len:
            raise errors.invalid_field(f.label, f"is too long (maximum {f.max_len} characters)")
        if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in text):
            raise errors.invalid_field(f.label, "contains control characters")
        if f.pattern and not re.fullmatch(f.pattern, text):
            raise errors.invalid_field(f.label, f.problem)
        out[f.name] = text
    return out


def _clean_server_url(url: str) -> str:
    parsed = urlparse(url)
    try:
        _ = parsed.port
    except ValueError:
        raise errors.invalid_field("API server URL", "the port number is not valid") from None
    if parsed.scheme != "https" or not parsed.hostname:
        raise errors.invalid_field("API server URL", "must start with https:// and include a host, e.g. https://10.0.0.5:6443")
    if parsed.username or parsed.password or parsed.query or parsed.fragment or re.search(r"\s", url):
        raise errors.invalid_field("API server URL", "must be a plain URL (no spaces, login, query or fragment)")
    return url.rstrip("/")


# ---------------------------------------------------------------------------
# Running external commands
# ---------------------------------------------------------------------------

def _which(cli: str) -> str | None:
    return shutil.which(cli)


def _run_cli(spec: ProviderSpec, argv: list[str], env_extra: dict | None = None) -> subprocess.CompletedProcess:
    exe = _which(argv[0])
    if not exe:
        raise errors.cli_not_installed(argv[0], spec.install_hint)
    env = {**os.environ, **(env_extra or {})}
    logger.info("Adding cluster via {} ({})", spec.id, argv[0])
    try:
        proc = subprocess.run(
            [exe, *argv[1:]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,  # never wait for an interactive prompt
            timeout=settings.cluster_command_timeout_seconds,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise errors.provider_failed(
            f"{spec.label}: the command timed out",
            f"'{argv[0]}' did not finish within {settings.cluster_command_timeout_seconds}s.",
            ["Check your network connection or VPN", "Run the same command in a terminal to see where it waits"],
        ) from None
    if proc.returncode != 0:
        raise _failure(spec, proc)
    return proc


_DIAGNOSES: dict[str, list[tuple[str, str]]] = {
    "eks": [
        (r"Unable to locate credentials|NoCredentialProviders|could not be found", "Sign in on the backend machine first: run 'aws configure' or 'aws sso login'"),
        (r"ResourceNotFound|No cluster found", "Check the cluster name and region"),
        (r"AccessDenied|not authorized|UnauthorizedOperation", "Your AWS user needs the eks:DescribeCluster permission"),
        (r"profile .* could not be found|ProfileNotFound", "Check the AWS profile name (see 'aws configure list-profiles')"),
    ],
    "aks": [
        (r"az login|Please run|AADSTS|not logged in", "Sign in on the backend machine first: run 'az login'"),
        (r"ResourceNotFound|could not be found|was not found", "Check the resource group and cluster name"),
        (r"AuthorizationFailed|does not have authorization", "Your account needs the 'Azure Kubernetes Service Cluster User' role on this cluster"),
        (r"SubscriptionNotFound|subscription", "Check the subscription ID, or leave it empty to use your default one"),
    ],
    "gke": [
        (r"do not currently have an active account|gcloud auth login|Reauthentication", "Sign in on the backend machine first: run 'gcloud auth login'"),
        (r"NOT_FOUND|was not found|Not found", "Check the cluster name, location and project"),
        (r"PERMISSION_DENIED|does not have permission|403", "Your account needs the container.clusters.get permission"),
    ],
    "kind": [
        (r"unknown cluster|no nodes found|not found|could not locate|control plane", "List your kind clusters with: kind get clusters"),
        (r"Cannot connect to the Docker daemon|docker", "Start Docker (or WSL if Docker runs inside it)"),
    ],
}


def _failure(spec: ProviderSpec, proc: subprocess.CompletedProcess) -> errors.AppError:
    text = redact((proc.stderr or proc.stdout or "").strip())
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "The command failed without a message")
    hints = [hint for pattern, hint in _DIAGNOSES.get(spec.id, []) if re.search(pattern, text, re.IGNORECASE)]
    if not hints:
        hints = ["Run the same command in a terminal on the backend machine to see the full output"]
    return errors.provider_failed(f"{spec.label}: could not add the cluster", truncate(first, 400), hints)


def _fragment_from_file(path: Path, command: str) -> Fragment:
    config = store.load_fragment(path)
    warnings = []
    for helper in sorted(store.exec_commands(config)):
        if not _which(helper):
            warnings.append(
                f"This cluster logs in through '{helper}', which is not installed on the backend machine. "
                "Install it, otherwise investigations will fail to connect."
            )
    return Fragment(config=config, command=command, warnings=warnings)


# ---------------------------------------------------------------------------
# Builders (one per provider)
# ---------------------------------------------------------------------------

def _build_kubeconfig(spec: ProviderSpec, v: dict, tmp: Path) -> Fragment:
    text = v["kubeconfig"]
    if len(text) > MAX_KUBECONFIG_CHARS or "\x00" in text:
        raise errors.invalid_kubeconfig("The file is too large or is not a text file.")
    path = tmp / "pasted.yaml"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return _fragment_from_file(path, "")


def _build_token(spec: ProviderSpec, v: dict, tmp: Path) -> Fragment:
    server = _clean_server_url(v["server"])
    token = v["token"]
    if len(token) > MAX_TOKEN_CHARS or not TOKEN_RE.fullmatch(token):
        raise errors.invalid_field("Access token", "must be a single token without spaces (letters, numbers and . _ ~ + / = - only)")
    cluster: dict = {"server": server}
    warnings: list[str] = []
    ca = v["ca_cert"]
    if ca:
        if len(ca) > MAX_PEM_CHARS or not PEM_RE.fullmatch(ca.strip()):
            raise errors.invalid_field("CA certificate", "must be a PEM certificate (-----BEGIN CERTIFICATE----- ... -----END CERTIFICATE-----)")
        cluster["certificate-authority-data"] = base64.b64encode(ca.strip().encode()).decode()
    elif v["insecure"]:
        cluster["insecure-skip-tls-verify"] = True
        warnings.append("TLS verification is turned off for this cluster, so the connection cannot be authenticated. Add the CA certificate when you can.")
    config = store.empty_config()
    config["clusters"] = [{"name": "cluster", "cluster": cluster}]
    config["users"] = [{"name": "user", "user": {"token": token}}]
    host = urlparse(server).hostname or "cluster"
    config["contexts"] = [{"name": f"k8s-{re.sub(r'[^A-Za-z0-9.-]', '-', host)}"[:63], "context": {"cluster": "cluster", "user": "user"}}]
    return Fragment(config=config, command="", warnings=warnings)


def _build_eks(spec: ProviderSpec, v: dict, tmp: Path) -> Fragment:
    out = tmp / "eks.yaml"
    argv = ["aws", "eks", "update-kubeconfig", "--name", v["cluster_name"], "--region", v["region"], "--kubeconfig", str(out)]
    shown = f"aws eks update-kubeconfig --name {v['cluster_name']} --region {v['region']}"
    if v["profile"]:
        argv += ["--profile", v["profile"]]
        shown += f" --profile {v['profile']}"
    _run_cli(spec, argv)
    return _fragment_from_file(out, shown)


def _build_aks(spec: ProviderSpec, v: dict, tmp: Path) -> Fragment:
    out = tmp / "aks.yaml"
    argv = ["az", "aks", "get-credentials", "--resource-group", v["resource_group"], "--name", v["cluster_name"],
            "--file", str(out), "--overwrite-existing"]
    shown = f"az aks get-credentials --resource-group {v['resource_group']} --name {v['cluster_name']}"
    if v["subscription"]:
        argv += ["--subscription", v["subscription"]]
        shown += f" --subscription {v['subscription']}"
    _run_cli(spec, argv)
    return _fragment_from_file(out, shown)


def _build_gke(spec: ProviderSpec, v: dict, tmp: Path) -> Fragment:
    out = tmp / "gke.yaml"
    location_flag = "--zone" if v["location"].count("-") == 2 else "--region"
    argv = ["gcloud", "container", "clusters", "get-credentials", v["cluster_name"], location_flag, v["location"], "--project", v["project"]]
    shown = f"gcloud container clusters get-credentials {v['cluster_name']} {location_flag} {v['location']} --project {v['project']}"
    _run_cli(spec, argv, env_extra={"KUBECONFIG": str(out), "USE_GKE_GCLOUD_AUTH_PLUGIN": "True"})
    return _fragment_from_file(out, shown)


def _kind_argv(name: str) -> tuple[list[str], str]:
    if _which("kind"):
        return ["kind", "get", "kubeconfig", "--name", name], f"kind get kubeconfig --name {name}"
    if sys.platform == "win32" and _which("wsl"):
        # kind often runs inside WSL while the backend runs on Windows
        return (["wsl.exe", "--", "bash", "-lc", f"kind get kubeconfig --name {name}"],
                f"wsl -- kind get kubeconfig --name {name}")
    raise errors.cli_not_installed("kind", KIND_INSTALL_HINT)


def _build_kind(spec: ProviderSpec, v: dict, tmp: Path) -> Fragment:
    argv, shown = _kind_argv(v["cluster_name"])
    proc = _run_cli(spec, argv)
    text = proc.stdout
    start = text.find("apiVersion:")  # ignore any shell start-up noise before the YAML
    if start == -1:
        raise errors.provider_failed(f"{spec.label}: unexpected output", "kind did not return a kubeconfig.",
                                     ["List your kind clusters with: kind get clusters"])
    path = tmp / "kind.yaml"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text[start:])
    return _fragment_from_file(path, shown)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

KIND_INSTALL_HINT = "Install kind (https://kind.sigs.k8s.io/docs/user/quick-start/#installation) on the backend machine or inside WSL"

_NAME_HELP = "Letters, numbers, dashes and underscores"

PROVIDERS: dict[str, ProviderSpec] = {}


def _register(spec: ProviderSpec) -> None:
    PROVIDERS[spec.id] = spec


_register(ProviderSpec(
    id="eks", label="AWS EKS", group="Cloud",
    description="Amazon Elastic Kubernetes Service. Uses the AWS login already set up on the backend machine.",
    cli="aws", install_hint="Install the AWS CLI (https://aws.amazon.com/cli/) and run 'aws configure'",
    command_template="aws eks update-kubeconfig --name {cluster_name} --region {region}",
    fields=(
        FieldSpec("cluster_name", "Cluster name", placeholder="my-eks-cluster", help=_NAME_HELP,
                  pattern=r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", problem="use letters, numbers, dashes or underscores"),
        FieldSpec("region", "AWS region", placeholder="us-east-1",
                  pattern=r"[a-z]{2}(?:-[a-z]+)+-\d", problem="must look like us-east-1 or eu-central-1"),
        FieldSpec("profile", "AWS profile", required=False, placeholder="default (optional)",
                  help="Only needed if you use named profiles",
                  pattern=r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}", problem="use letters, numbers, dots, dashes or underscores"),
    ),
))
_register(ProviderSpec(
    id="aks", label="Azure AKS", group="Cloud",
    description="Azure Kubernetes Service. Uses the Azure login ('az login') of the backend machine.",
    cli="az", install_hint="Install the Azure CLI (https://learn.microsoft.com/cli/azure/install-azure-cli) and run 'az login'",
    command_template="az aks get-credentials --resource-group {resource_group} --name {cluster_name}",
    fields=(
        FieldSpec("resource_group", "Resource group", placeholder="my-resource-group",
                  pattern=r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,89}", problem="use letters, numbers, dots, dashes or underscores"),
        FieldSpec("cluster_name", "Cluster name", placeholder="my-aks-cluster", help=_NAME_HELP,
                  pattern=r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", problem="use letters, numbers, dashes or underscores"),
        FieldSpec("subscription", "Subscription ID", required=False, placeholder="optional, e.g. 00000000-0000-0000-0000-000000000000",
                  help="Leave empty to use your default subscription",
                  pattern=r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", problem="must be a subscription GUID"),
    ),
))
_register(ProviderSpec(
    id="gke", label="Google GKE", group="Cloud",
    description="Google Kubernetes Engine. Uses the gcloud login of the backend machine.",
    cli="gcloud", install_hint="Install the Google Cloud CLI (https://cloud.google.com/sdk/docs/install), run 'gcloud auth login' and install gke-gcloud-auth-plugin",
    command_template="gcloud container clusters get-credentials {cluster_name} --region {location} --project {project}",
    fields=(
        FieldSpec("cluster_name", "Cluster name", placeholder="my-gke-cluster",
                  pattern=r"[a-z][a-z0-9-]{0,39}", problem="use lowercase letters, numbers and dashes"),
        FieldSpec("location", "Region or zone", placeholder="us-central1 or us-central1-a", help="A region (us-central1) or a zone (us-central1-a)",
                  pattern=r"[a-z]+-[a-z]+[0-9]+(?:-[a-z])?", problem="must look like us-central1 or us-central1-a"),
        FieldSpec("project", "Project ID", placeholder="my-project-123456",
                  pattern=r"[a-z][a-z0-9-]{4,28}[a-z0-9]", problem="must be a valid Google Cloud project ID"),
    ),
))
_register(ProviderSpec(
    id="kind", label="Local: kind", group="Local",
    description="A kind cluster on this computer (Docker). Also finds kind inside WSL when the backend runs on Windows.",
    cli="kind", install_hint=KIND_INSTALL_HINT,
    command_template="kind get kubeconfig --name {cluster_name}",
    fields=(
        FieldSpec("cluster_name", "kind cluster name", default="kind", placeholder="kind",
                  help="List yours with: kind get clusters",
                  pattern=r"[a-z0-9][a-z0-9.-]{0,49}", problem="use lowercase letters, numbers, dots or dashes"),
    ),
))
_register(ProviderSpec(
    id="token", label="API server URL + access token", group="Other",
    description="On-prem, Rancher, or any cluster reachable by URL. Works well with a read-only ServiceAccount token. No command is run.",
    asks_display_name=True,
    fields=(
        FieldSpec("server", "API server URL", placeholder="https://10.0.0.5:6443", max_len=300),
        FieldSpec("token", "Access token", type="password", placeholder="eyJhbGciOi...", max_len=MAX_TOKEN_CHARS,
                  help="Stays on the backend machine and is stored in your kubeconfig"),
        FieldSpec("ca_cert", "CA certificate", type="textarea", required=False, allow_upload=True, max_len=MAX_PEM_CHARS,
                  placeholder="-----BEGIN CERTIFICATE-----", help="PEM text. Leave empty if the server uses a publicly trusted certificate"),
        FieldSpec("insecure", "Skip TLS verification (not recommended)", type="checkbox", required=False, default=False,
                  help="Only for testing. Ignored when a CA certificate is given"),
    ),
))
_register(ProviderSpec(
    id="kubeconfig", label="Paste or upload a kubeconfig", group="Other",
    description="You already have a kubeconfig file for the cluster. Every cluster in it is added. No command is run.",
    asks_display_name=False,
    fields=(
        FieldSpec("kubeconfig", "Kubeconfig", type="textarea", allow_upload=True, max_len=MAX_KUBECONFIG_CHARS,
                  placeholder="apiVersion: v1\nkind: Config\n...",
                  help="Must be self-contained (certificates embedded). Export one with: kubectl config view --flatten --raw"),
    ),
))

_BUILDERS = {
    "eks": _build_eks, "aks": _build_aks, "gke": _build_gke,
    "kind": _build_kind, "token": _build_token, "kubeconfig": _build_kubeconfig,
}

_DEFAULT_ALIAS = {
    "eks": lambda v: f"eks-{v['cluster_name']}",
    "aks": lambda v: f"aks-{v['cluster_name']}",
    "gke": lambda v: f"gke-{v['cluster_name']}",
}


def get_provider(provider_id: str) -> ProviderSpec:
    spec = PROVIDERS.get(provider_id)
    if not spec:
        raise errors.invalid_field("Where is your cluster?", "choose one of the listed options")
    return spec


def build_fragment(spec: ProviderSpec, values: dict, tmp: Path) -> Fragment:
    return _BUILDERS[spec.id](spec, values, tmp)


def default_alias(spec: ProviderSpec, values: dict) -> str | None:
    make = _DEFAULT_ALIAS.get(spec.id)
    return make(values)[:63] if make else None


def cli_available(spec: ProviderSpec) -> bool:
    if spec.cli is None:
        return True
    if _which(spec.cli):
        return True
    return spec.id == "kind" and sys.platform == "win32" and bool(_which("wsl"))


def public_view(spec: ProviderSpec) -> dict:
    return {
        "id": spec.id,
        "label": spec.label,
        "group": spec.group,
        "description": spec.description,
        "command_template": spec.command_template,
        "requires_cli": spec.cli,
        "cli_available": cli_available(spec),
        "install_hint": spec.install_hint,
        "asks_display_name": spec.asks_display_name,
        "fields": [f.public() for f in spec.fields],
    }
