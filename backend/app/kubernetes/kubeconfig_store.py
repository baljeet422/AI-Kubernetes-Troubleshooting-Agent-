"""Reading, merging and safely writing the kubeconfig file the agent uses.

Adding a cluster never lets another tool edit your real kubeconfig. Instead:
  1. the new cluster is produced as a separate fragment (a temporary kubeconfig),
  2. the fragment is checked (no surprise programs, no references to local files),
  3. it is merged into a copy of your kubeconfig in memory,
  4. the copy is validated with kubectl, your file is backed up, and then replaced atomically.

All parsing and writing goes through `kubectl config view`, so no YAML library is needed.
"""

import copy
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from app.core import errors
from app.kubernetes.kubectl import KubectlExecutor, resolve_kubeconfig_path

MAX_BACKUPS = 5

# Credential helpers a kubeconfig may run. Any other command could execute an arbitrary
# program the next time kubectl talks to the cluster, so those kubeconfigs are refused.
ALLOWED_EXEC_COMMANDS = {
    "aws",
    "aws-iam-authenticator",
    "gke-gcloud-auth-plugin",
    "gcloud",
    "kubelogin",
    "az",
    "kubectl-oidc_login",
    "tsh",
}


def target_path() -> Path:
    """The single kubeconfig file new clusters are written to."""
    explicit = resolve_kubeconfig_path()
    if explicit:
        return Path(explicit)
    first = next((p for p in os.environ.get("KUBECONFIG", "").split(os.pathsep) if p), "")
    return Path(first) if first else Path.home() / ".kube" / "config"


def empty_config() -> dict:
    return {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [],
        "users": [],
        "contexts": [],
        "current-context": "",
        "preferences": {},
    }


def _normalize(cfg: dict) -> dict:
    out = dict(cfg)
    for key in ("clusters", "users", "contexts"):
        out[key] = list(cfg.get(key) or [])
    out.setdefault("apiVersion", "v1")
    out.setdefault("kind", "Config")
    out["current-context"] = cfg.get("current-context") or ""
    out["preferences"] = cfg.get("preferences") or {}
    return out


def read_config(path: Path, *, flatten: bool = False) -> dict:
    """Parse a kubeconfig file into a dict. `flatten` embeds referenced certificate files."""
    if not path.is_file():
        return empty_config()
    args = ["config", "view", "--raw"] + (["--flatten"] if flatten else [])
    result = KubectlExecutor(kubeconfig=str(path)).run_json(args)
    if result.error_type == "not_installed":
        raise errors.kubectl_not_installed()
    if not result.success or not isinstance(result.data, dict):
        raise errors.invalid_kubeconfig(result.error_message or "kubectl could not read the file")
    return _normalize(result.data)


# ---------------------------------------------------------------------------
# Fragment safety
# ---------------------------------------------------------------------------

def _exec_name(command: str) -> str:
    name = Path(command.replace("\\", "/")).name.lower()
    return re.sub(r"\.(exe|cmd|bat)$", "", name)


def exec_commands(cfg: dict) -> set[str]:
    found = set()
    for entry in cfg.get("users") or []:
        exec_cfg = (entry.get("user") or {}).get("exec")
        if exec_cfg and exec_cfg.get("command"):
            found.add(_exec_name(str(exec_cfg["command"])))
    return found


def assert_safe_fragment(cfg: dict) -> None:
    """Refuse kubeconfigs that read local files or run unknown programs."""
    for entry in cfg.get("clusters") or []:
        if (entry.get("cluster") or {}).get("certificate-authority"):
            raise errors.unsafe_kubeconfig(
                f"Cluster '{entry.get('name')}' points to a certificate file on the computer that made it.",
                "Export a self-contained file with: kubectl config view --flatten --raw",
            )
    for entry in cfg.get("users") or []:
        user = entry.get("user") or {}
        for key in ("client-certificate", "client-key", "tokenFile"):
            if user.get(key):
                raise errors.unsafe_kubeconfig(
                    f"User '{entry.get('name')}' refers to a file ({key}) instead of embedding it.",
                    "Export a self-contained file with: kubectl config view --flatten --raw",
                )
        if ((user.get("auth-provider") or {}).get("config") or {}).get("cmd-path"):
            raise errors.unsafe_kubeconfig(
                f"User '{entry.get('name')}' uses an auth provider that runs a program (cmd-path).",
                "Use a kubeconfig that logs in with a token, a certificate or a standard cloud plugin",
            )
    for command in exec_commands(cfg):
        if command not in ALLOWED_EXEC_COMMANDS:
            raise errors.unsafe_kubeconfig(
                f"The kubeconfig runs '{command}' to log in, which is not a recognised login helper.",
                "Allowed helpers: " + ", ".join(sorted(ALLOWED_EXEC_COMMANDS)),
            )


def load_fragment(path: Path) -> dict:
    """Read a freshly produced kubeconfig fragment: safety check first, then embed its files."""
    assert_safe_fragment(read_config(path, flatten=False))
    return read_config(path, flatten=True)


# ---------------------------------------------------------------------------
# Merging
# ---------------------------------------------------------------------------

@dataclass
class MergeResult:
    config: dict
    added: list[str]
    replaced: list[str]


def _unique(base: str, taken: set[str]) -> str:
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def merge(target: dict, fragment: dict, alias: str | None, replace: bool) -> MergeResult:
    """Add the fragment's contexts to a copy of `target`.

    Cluster and user entries are renamed after their context so they can never overwrite
    entries that belong to a different context. The current-context is left alone.
    """
    frag_contexts = fragment.get("contexts") or []
    if not frag_contexts:
        raise errors.invalid_kubeconfig("It contains no contexts, so there is no cluster to add.")

    clusters_by_name = {c["name"]: c for c in fragment.get("clusters") or []}
    users_by_name = {u["name"]: u for u in fragment.get("users") or []}

    single = len(frag_contexts) == 1
    finals = [alias if (alias and single) else ctx["name"] for ctx in frag_contexts]
    if len(set(finals)) != len(finals):
        raise errors.invalid_kubeconfig("It contains two contexts with the same name.")

    merged = copy.deepcopy(target)
    existing = {c["name"] for c in merged["contexts"]}
    conflicts = [n for n in finals if n in existing]
    if conflicts and not replace:
        raise errors.context_exists(conflicts)

    if conflicts:  # drop the old entries, and the cluster/user entries only they used
        removed = [c for c in merged["contexts"] if c["name"] in conflicts]
        merged["contexts"] = [c for c in merged["contexts"] if c["name"] not in conflicts]
        still_used_clusters = {(c.get("context") or {}).get("cluster") for c in merged["contexts"]}
        still_used_users = {(c.get("context") or {}).get("user") for c in merged["contexts"]}
        for old in removed:
            spec = old.get("context") or {}
            if spec.get("cluster") not in still_used_clusters:
                merged["clusters"] = [c for c in merged["clusters"] if c["name"] != spec.get("cluster")]
            if spec.get("user") and spec["user"] not in still_used_users:
                merged["users"] = [u for u in merged["users"] if u["name"] != spec["user"]]

    cluster_map: dict[str, str] = {}
    user_map: dict[str, str] = {}
    for ctx, final in zip(frag_contexts, finals):
        spec = ctx.get("context") or {}
        old_cluster, old_user = spec.get("cluster"), spec.get("user")
        if old_cluster not in clusters_by_name:
            raise errors.invalid_kubeconfig(f"Context '{ctx['name']}' points to a cluster entry that is missing.")
        if old_cluster not in cluster_map:
            new_name = _unique(final, {c["name"] for c in merged["clusters"]})
            entry = copy.deepcopy(clusters_by_name[old_cluster])
            entry["name"] = new_name
            merged["clusters"].append(entry)
            cluster_map[old_cluster] = new_name

        new_user = ""
        if old_user:
            if old_user not in users_by_name:
                raise errors.invalid_kubeconfig(f"Context '{ctx['name']}' points to a user entry that is missing.")
            if old_user not in user_map:
                new_name = _unique(final, {u["name"] for u in merged["users"]})
                entry = copy.deepcopy(users_by_name[old_user])
                entry["name"] = new_name
                merged["users"].append(entry)
                user_map[old_user] = new_name
            new_user = user_map[old_user]

        new_spec = {k: v for k, v in spec.items() if k not in ("cluster", "user")}
        new_spec["cluster"] = cluster_map[old_cluster]
        if new_user:
            new_spec["user"] = new_user
        merged["contexts"].append({"name": final, "context": new_spec})

    if not merged["current-context"]:
        merged["current-context"] = finals[0]
    return MergeResult(config=merged, added=finals, replaced=conflicts)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _backup(path: Path) -> str | None:
    if not path.is_file():
        return None
    name = f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
    backup = path.with_name(name)
    n = 1
    while backup.exists():
        n += 1
        backup = path.with_name(f"{name}-{n}")
    backup.write_bytes(path.read_bytes())
    try:
        os.chmod(backup, 0o600)
    except OSError:
        pass
    old = sorted(path.parent.glob(f"{path.name}.bak-*"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in old[MAX_BACKUPS:]:
        try:
            stale.unlink()
        except OSError:
            logger.warning("Could not remove old kubeconfig backup {}", stale.name)
    return backup.name


def _replace_file(src: str, dst: Path) -> None:
    for attempt in range(5):  # Windows may briefly lock the file while kubectl reads it
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.2)


def write_config(path: Path, config: dict, expect: list[str]) -> str | None:
    """Validate and atomically write `config` to `path`. Returns the backup file name, if any."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_json: str | None = None
    tmp_yaml: str | None = None
    try:
        fd, tmp_json = tempfile.mkstemp(prefix=".kubeconfig-", suffix=".json", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(config, f)

        rendered = KubectlExecutor(kubeconfig=tmp_json).run(["config", "view", "--raw"])
        if not rendered.success:
            raise errors.invalid_kubeconfig(rendered.error_message or "kubectl could not render the merged file")

        tmp_yaml = f"{path}.tmp-{os.getpid()}"
        fd = os.open(tmp_yaml, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(rendered.stdout)

        check = KubectlExecutor(kubeconfig=tmp_yaml).run(["config", "get-contexts", "-o", "name"])
        if not check.success or not set(expect) <= set(check.stdout.split()):
            raise errors.AppError(
                "kubeconfig_write_failed",
                "Could not update the kubeconfig",
                "The merged kubeconfig did not pass validation, so your file was left unchanged.",
                http_status=500,
            )

        backup = _backup(path)
        _replace_file(tmp_yaml, path)
        tmp_yaml = None
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        logger.info("kubeconfig {} updated (backup: {})", path, backup)
        return backup
    finally:
        for leftover in (tmp_json, tmp_yaml):
            if leftover:
                try:
                    os.unlink(leftover)
                except OSError:
                    pass
