"""Investigation endpoints.

POST /investigate  ->  Collect Kubernetes evidence -> AI agent -> diagnosis -> save history
"""

import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from loguru import logger

from app.ai.agent import KubernetesAIAgent
from app.api.deps import current_user
from app.core import errors
from app.kubernetes import cluster_manager
from app.models.schemas import InvestigateRequest
from app.services.insforge import AuthUser, insforge_service
from app.services.investigation_service import InvestigationService
from app.services.progress import ProgressReporter, get_progress

router = APIRouter(tags=["investigations"])


@router.post("/investigate")
def investigate(request: InvestigateRequest, user: AuthUser = Depends(current_user)) -> dict:
    started = time.monotonic()
    context = request.context or cluster_manager.list_contexts()["current_context"]
    if not context:
        raise errors.AppError(
            code="no_context",
            title="No cluster selected",
            message="Your kubeconfig has no current context. Pick a cluster to investigate.",
            http_status=400,
        )

    investigation_id = request.investigation_id
    namespace = request.namespace
    progress = ProgressReporter(investigation_id, user)
    record = {
        "id": investigation_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "cluster_context": context,
        "namespace": namespace or "all",
    }

    # 1. Kubernetes investigation layer
    try:
        evidence = InvestigationService(context, namespace).run(progress)
    except errors.AppError as exc:
        _fail(progress, user, record, exc.title, started)
        raise

    # 2. AI reasoning layer
    progress.update("ai", "running", "Correlating logs, events and deployment state")
    try:
        diagnosis = KubernetesAIAgent().diagnose(evidence)
    except Exception as exc:  # never leak a stack trace to the UI
        logger.exception("Diagnosis failed: {}", exc)
        _fail(progress, user, record, "AI diagnosis failed", started)
        raise errors.AppError("diagnosis_failed", "Diagnosis failed",
                              "The AI agent could not produce a diagnosis. Check backend logs.",
                              http_status=500) from exc

    progress.update("ai", "done", "AI reasoning" if diagnosis["source"] == "ai" else
                    ("Skipped - cluster healthy" if diagnosis["source"] == "healthy" else "Rule-based fallback"))
    progress.update("root_cause", "done", diagnosis["root_cause"])
    progress.finish("done")

    duration_ms = int((time.monotonic() - started) * 1000)
    status = "issue_found" if diagnosis["issue_detected"] else "healthy"

    # 3. Investigation history (InsForge)
    insforge_service.save_investigation(user, {
        **record,
        "status": status,
        "root_cause": diagnosis["root_cause"],
        "category": diagnosis["category"],
        "confidence": diagnosis["confidence"],
        "duration_ms": duration_ms,
        "diagnosis": diagnosis,
    })

    return {
        "status": "success",
        "investigation_id": investigation_id,
        "context": context,
        "namespace": namespace or "all",
        "result": status,
        "duration_ms": duration_ms,
        "diagnosis": diagnosis,
        "steps": progress.steps,
        "investigation": evidence,
    }


def _fail(progress: ProgressReporter, user: AuthUser, record: dict, reason: str, started: float) -> None:
    for step in progress.steps:
        if step["status"] in ("pending", "running"):
            progress.update(step["step"], "failed" if step["status"] == "running" else "skipped",
                            reason if step["status"] == "running" else "")
    if not any(s["status"] == "failed" for s in progress.steps):
        progress.update("pods", "failed", reason)
    progress.finish("failed")
    insforge_service.save_investigation(user, {
        **record,
        "status": "failed",
        "root_cause": reason,
        "category": None,
        "confidence": None,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "diagnosis": None,
    })


@router.get("/investigations")
def list_investigations(limit: int = Query(default=20, ge=1, le=100),
                        user: AuthUser = Depends(current_user)) -> dict:
    return {"status": "success", "investigations": insforge_service.list_investigations(user, limit)}


@router.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: str, user: AuthUser = Depends(current_user)) -> dict:
    item = insforge_service.get_investigation(user, investigation_id)
    if not item:
        raise errors.AppError("not_found", "Investigation not found",
                              "This investigation does not exist or belongs to another user.", http_status=404)
    return {"status": "success", "investigation": item}


@router.get("/investigations/{investigation_id}/progress")
def investigation_progress(investigation_id: str, user: AuthUser = Depends(current_user)) -> dict:
    progress = get_progress(investigation_id, user.id)
    if not progress:
        raise errors.AppError("not_found", "No progress", "No running investigation with this id.", http_status=404)
    return {"status": "success", **progress}
