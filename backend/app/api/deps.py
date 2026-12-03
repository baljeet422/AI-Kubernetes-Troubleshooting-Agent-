"""Shared FastAPI dependencies."""

from fastapi import Header

from app.services.insforge import AuthUser, insforge_service


def current_user(authorization: str | None = Header(default=None)) -> AuthUser:
    """Resolve the signed-in InsForge user from `Authorization: Bearer <token>`.

    In local mode (INSFORGE_URL empty) every request is the local user.
    """
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    return insforge_service.verify_token(token)
