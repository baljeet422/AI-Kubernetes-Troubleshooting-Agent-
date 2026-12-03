"""FastAPI application - the orchestrator of the AI Kubernetes Agent."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger

from app.api import clusters, health, investigate
from app.core.config import settings
from app.core.errors import AppError, app_error_handler, unhandled_error_handler
from app.core.logging import setup_logging

setup_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("AI Kubernetes Agent backend starting")
    logger.info("Auth/history: {}", "InsForge" if settings.insforge_enabled else "local mode (no login)")
    logger.info("AI reasoning: {}", f"OpenRouter ({settings.openrouter_model})" if settings.ai_enabled
                else "disabled - OPENROUTER_API_KEY not set (rule-based fallback)")
    yield


app = FastAPI(
    title="AI Kubernetes Agent",
    description="On-demand AI troubleshooting for Kubernetes clusters",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    first = (exc.errors() or [{}])[0]
    field = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return JSONResponse(status_code=422, content={"status": "error", "error": {
        "code": "invalid_request",
        "title": "Invalid request",
        "message": f"{field}: {first.get('msg', 'invalid value')}" if field else first.get("msg", "invalid request"),
        "hints": [],
    }})


app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(Exception, unhandled_error_handler)

app.include_router(health.router)
app.include_router(clusters.router)
app.include_router(investigate.router)
