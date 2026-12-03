"""Adds clusters to the kubeconfig on the user's behalf.

Flow: validate input -> run the provider's command (or build the entry) into a temporary
fragment -> safety-check it -> merge into a copy of the kubeconfig -> validate, back up and
atomically replace the file -> check that the new cluster is reachable.
"""

import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from loguru import logger

from app.core import errors
from app.core.config import settings
from app.kubernetes import cluster_manager, kubeconfig_store as store, providers

_write_lock = threading.Lock()


def list_providers() -> dict:
    return {
        "management_enabled": settings.allow_cluster_management,
        "kubeconfig_target": str(store.target_path()),
        "providers": [providers.public_view(p) for p in providers.PROVIDERS.values()],
    }


def add_cluster(provider_id: str, raw_values: dict, display_name: str | None, replace_existing: bool) -> dict:
    if not settings.allow_cluster_management:
        raise errors.management_disabled()

    spec = providers.get_provider(provider_id)
    values = providers.clean_values(spec, raw_values or {})
    alias = providers.clean_alias(display_name) if spec.asks_display_name else None
    alias = alias or providers.default_alias(spec, values)

    with _write_lock:
        target = store.target_path()
        with tempfile.TemporaryDirectory(prefix="aik8s-") as tmp:
            fragment = providers.build_fragment(spec, values, Path(tmp))
            store.assert_safe_fragment(fragment.config)
            existing = store.read_config(target)
            merged = store.merge(existing, fragment.config, alias, replace_existing)
            backup = store.write_config(target, merged.config, expect=merged.added)

    logger.info("Added {} cluster(s) via {}: {}", len(merged.added), spec.id, merged.added)

    with ThreadPoolExecutor(max_workers=min(4, len(merged.added))) as pool:
        health = list(pool.map(cluster_manager.check_context, merged.added))

    warnings = list(fragment.warnings)
    for h in health:
        if h["status"] != "reachable":
            warnings.append(
                f"'{h['name']}' was added, but the backend cannot reach it yet: {h['error'] or h['status']}. "
                "Check your network/VPN and credentials."
            )

    names = ", ".join(f"'{n}'" for n in merged.added)
    verb = "Updated" if merged.replaced else "Added"
    return {
        "status": "success",
        "message": f"{verb} {names}.",
        "added": health,
        "replaced": merged.replaced,
        "warnings": warnings,
        "command": fragment.command,
        "backup": backup,
        "kubeconfig": str(target),
    }
