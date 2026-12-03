"""Small helpers shared by the inspectors."""

import re
from datetime import datetime, timezone

_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|authorization)"
    r"(\s*[=:]\s*|\s+)([^\s,;\"']+)"
)
_URL_CREDENTIALS = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)([^:/@\s]+):([^@/\s]+)@")


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def age_seconds(value: str | None) -> int | None:
    ts = parse_time(value)
    if not ts:
        return None
    return int((datetime.now(timezone.utc) - ts).total_seconds())


def human_age(seconds: int | None) -> str:
    if seconds is None:
        return "unknown"
    if seconds < 120:
        return f"{seconds}s"
    if seconds < 7200:
        return f"{seconds // 60}m"
    if seconds < 172800:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def redact(text: str) -> str:
    """Mask obvious secrets before evidence is stored or sent to the LLM."""
    text = _URL_CREDENTIALS.sub(r"\1\2:***@", text)
    return _SECRET_PATTERN.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)


def truncate(text: str, limit: int = 400) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 3] + "..."


def owner_of(metadata: dict) -> dict | None:
    """Return the controller owner of an object, mapping ReplicaSet -> Deployment name."""
    for ref in metadata.get("ownerReferences") or []:
        if ref.get("controller"):
            kind, name = ref.get("kind"), ref.get("name", "")
            if kind == "ReplicaSet":
                template_hash = (metadata.get("labels") or {}).get("pod-template-hash")
                if template_hash and name.endswith("-" + template_hash):
                    return {"kind": "Deployment", "name": name[: -(len(template_hash) + 1)]}
            return {"kind": kind, "name": name}
    return None


def selector_matches(selector: dict, labels: dict) -> bool:
    return bool(selector) and all(labels.get(k) == v for k, v in selector.items())
