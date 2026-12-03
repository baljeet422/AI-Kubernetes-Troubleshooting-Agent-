"""Cluster endpoints - list every context in the kubeconfig and check reachability."""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import current_user
from app.kubernetes import cluster_manager
from app.services import cluster_service
from app.services.insforge import AuthUser

router = APIRouter(prefix="/clusters", tags=["clusters"])


class AddClusterRequest(BaseModel):
    provider: str = Field(max_length=32, description="Provider id from GET /clusters/providers")
    values: dict[str, str | bool | None] = Field(default_factory=dict, description="Field values for that provider")
    context_name: str | None = Field(default=None, max_length=64, description="Optional display name for the cluster")
    replace_existing: bool = False


@router.get("/providers")
def providers(_: AuthUser = Depends(current_user)) -> dict:
    """Where a cluster can come from and what to ask the user for each option."""
    return {"status": "success", **cluster_service.list_providers()}


@router.post("/add")
def add_cluster(request: AddClusterRequest, _: AuthUser = Depends(current_user)) -> dict:
    """Add a cluster to the kubeconfig by running the matching command on the backend machine."""
    return cluster_service.add_cluster(request.provider, request.values, request.context_name, request.replace_existing)


@router.get("")
def list_clusters(_: AuthUser = Depends(current_user)) -> dict:
    return {"status": "success", **cluster_manager.list_contexts()}


@router.get("/health")
def clusters_health(
    context: str | None = Query(default=None, description="Check one context; omit to check all"),
    _: AuthUser = Depends(current_user),
) -> dict:
    if context:
        cluster_manager.validate_context(context)
        return {"status": "success", "clusters": [cluster_manager.check_context(context)]}
    return {"status": "success", "clusters": cluster_manager.check_all_contexts()}


@router.get("/namespaces")
def namespaces(context: str = Query(...), _: AuthUser = Depends(current_user)) -> dict:
    cluster_manager.validate_context(context)
    return {"status": "success", "context": context, "namespaces": cluster_manager.list_namespaces(context)}
