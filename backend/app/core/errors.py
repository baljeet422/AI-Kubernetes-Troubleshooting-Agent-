"""Beginner-friendly application errors.

Every error the UI can show is an AppError. It carries a short title, a plain
English message and a list of "please verify" hints, so the frontend never has
to display a stack trace.
"""

from fastapi import Request
from fastapi.responses import JSONResponse
from loguru import logger


class AppError(Exception):
    def __init__(
        self,
        code: str,
        title: str,
        message: str,
        hints: list[str] | None = None,
        http_status: int = 400,
    ):
        super().__init__(message)
        self.code = code
        self.title = title
        self.message = message
        self.hints = hints or []
        self.http_status = http_status

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "title": self.title,
            "message": self.message,
            "hints": self.hints,
        }


# ---- Kubernetes errors -------------------------------------------------------

def kubeconfig_missing(path: str) -> AppError:
    return AppError(
        code="kubeconfig_missing",
        title="Kubeconfig not found",
        message=f"No kubeconfig file was found at '{path}'.",
        hints=[
            "Set KUBECONFIG_PATH in backend/.env to your kubeconfig file",
            "Or create a local cluster (kind, minikube, Docker Desktop) so ~/.kube/config exists",
            "When running in Docker, mount your kubeconfig into the backend container",
        ],
        http_status=503,
    )


def kubectl_not_installed() -> AppError:
    return AppError(
        code="kubectl_not_installed",
        title="kubectl is not installed",
        message="The backend could not find the kubectl binary.",
        hints=[
            "Install kubectl: https://kubernetes.io/docs/tasks/tools/",
            "Make sure kubectl is on the PATH of the backend process",
        ],
        http_status=503,
    )


def cluster_unreachable(context: str, detail: str = "") -> AppError:
    message = f"Unable to connect to Kubernetes cluster '{context}'."
    if detail:
        message += f" ({detail})"
    return AppError(
        code="cluster_unreachable",
        title="Unable to connect to Kubernetes cluster",
        message=message,
        hints=[
            "kubeconfig path",
            "cluster access (is the cluster running?)",
            "kubectl permissions",
        ],
        http_status=503,
    )


def cluster_unauthorized(context: str) -> AppError:
    return AppError(
        code="cluster_unauthorized",
        title="Kubernetes rejected the credentials",
        message=f"The credentials for context '{context}' were rejected or have expired.",
        hints=[
            "Refresh your cloud login (e.g. aws/gcloud/az) and try again",
            "Check the user entry for this context in your kubeconfig",
        ],
        http_status=503,
    )


def unknown_context(context: str) -> AppError:
    return AppError(
        code="unknown_context",
        title="Unknown cluster",
        message=f"The context '{context}' does not exist in your kubeconfig.",
        hints=["Refresh the cluster list and pick one of the listed clusters"],
        http_status=404,
    )


# ---- Adding clusters ---------------------------------------------------------

def management_disabled() -> AppError:
    return AppError(
        code="cluster_management_disabled",
        title="Adding clusters is turned off",
        message="This server does not allow adding clusters from the dashboard.",
        hints=["Set ALLOW_CLUSTER_MANAGEMENT=true in backend/.env and restart the backend"],
        http_status=403,
    )


def invalid_field(label: str, problem: str) -> AppError:
    return AppError(
        code="invalid_field",
        title="Please check the form",
        message=f"{label}: {problem}",
        http_status=400,
    )


def context_exists(names: list[str]) -> AppError:
    shown = ", ".join(f"'{n}'" for n in names)
    return AppError(
        code="context_exists",
        title="A cluster with this name already exists",
        message=f"Your kubeconfig already has {shown}.",
        hints=[
            "Choose a different display name",
            "Or tick 'Replace the existing entry' to refresh it (a backup of your kubeconfig is kept)",
        ],
        http_status=409,
    )


def cli_not_installed(cli: str, hint: str) -> AppError:
    return AppError(
        code="cli_not_installed",
        title=f"'{cli}' is not installed on the backend machine",
        message=f"The backend needs the {cli} command to add this cluster, but could not find it.",
        hints=[hint, "Restart the backend after installing so it picks up the new PATH"],
        http_status=503,
    )


def provider_failed(title: str, detail: str, hints: list[str]) -> AppError:
    return AppError(code="provider_failed", title=title, message=detail, hints=hints, http_status=502)


def invalid_kubeconfig(detail: str) -> AppError:
    return AppError(
        code="invalid_kubeconfig",
        title="This kubeconfig cannot be used",
        message=detail,
        hints=["Export a self-contained file with: kubectl config view --flatten --raw"],
        http_status=400,
    )


def unsafe_kubeconfig(detail: str, hint: str) -> AppError:
    return AppError(
        code="unsafe_kubeconfig",
        title="This kubeconfig was not accepted",
        message=detail,
        hints=[hint],
        http_status=400,
    )


# ---- Auth errors -------------------------------------------------------------

def not_authenticated() -> AppError:
    return AppError(
        code="not_authenticated",
        title="Please sign in",
        message="Your session is missing or has expired.",
        hints=["Sign in again and retry"],
        http_status=401,
    )


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    logger.warning("AppError {}: {}", exc.code, exc.message)
    return JSONResponse(
        status_code=exc.http_status,
        content={"status": "error", "error": exc.to_dict()},
    )


async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error: {}", exc)
    return JSONResponse(
        status_code=500,
        content={
            "status": "error",
            "error": {
                "code": "internal_error",
                "title": "Something went wrong",
                "message": "The backend hit an unexpected error. Check the backend logs for details.",
                "hints": [],
            },
        },
    )
