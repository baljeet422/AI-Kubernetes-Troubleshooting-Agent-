from fastapi import APIRouter

from app.core.config import settings
from app.models.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="healthy", service=settings.app_name)


@router.get("/config")
def public_config() -> dict:
    """Non-secret feature flags so the UI can explain what is configured."""
    return {
        "service": settings.app_name,
        "auth_mode": "insforge" if settings.insforge_enabled else "local",
        "ai_enabled": settings.ai_enabled,
        "model": settings.openrouter_model if settings.ai_enabled else None,
    }
