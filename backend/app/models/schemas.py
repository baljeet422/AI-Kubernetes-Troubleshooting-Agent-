"""Request / response models for the API."""

import re
import uuid

from pydantic import BaseModel, Field, field_validator

# Kubernetes namespace names are DNS-1123 labels
_NAMESPACE_RE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")


class InvestigateRequest(BaseModel):
    context: str | None = Field(
        default=None,
        description="kubeconfig context (cluster) to investigate. Defaults to the current context.",
        max_length=253,
    )
    namespace: str | None = Field(default=None, description="Namespace to investigate. Empty = all namespaces.")
    investigation_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Client-generated UUID, used for realtime progress. Generated if omitted.",
    )

    @field_validator("namespace")
    @classmethod
    def _namespace(cls, v: str | None) -> str | None:
        if v is None or v.strip() in ("", "all", "*"):
            return None
        v = v.strip()
        if not _NAMESPACE_RE.match(v):
            raise ValueError("namespace must be a valid Kubernetes namespace name")
        return v

    @field_validator("investigation_id")
    @classmethod
    def _investigation_id(cls, v: str | None) -> str:
        if not v:
            return str(uuid.uuid4())
        return str(uuid.UUID(v))  # raises ValueError when not a UUID


class HealthResponse(BaseModel):
    status: str
    service: str
