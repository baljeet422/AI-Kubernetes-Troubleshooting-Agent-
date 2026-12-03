"""Application settings loaded from environment variables (and backend/.env)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ai-kubernetes-agent"

    # AI reasoning
    openrouter_api_key: str = ""
    openrouter_model: str = "openai/gpt-4o-mini"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_timeout_seconds: float = 90.0
    llm_max_retries: int = 3
    # Upper bound for the model's output. Reasoning models spend part of it on hidden
    # "thinking", so keep this generous. It is a cap, not a target.
    llm_max_tokens: int = 8000

    # Kubernetes
    kubeconfig_path: str = ""
    kubectl_binary: str = "kubectl"
    kubectl_timeout_seconds: int = 20
    # Lets the dashboard add clusters (runs aws/az/gcloud/kind and edits the kubeconfig).
    # Turn off on shared or public deployments.
    allow_cluster_management: bool = True
    cluster_command_timeout_seconds: int = 90

    # InsForge
    insforge_url: str = ""
    insforge_anon_key: str = ""

    # Server
    cors_origins: str = "http://localhost:3000"
    log_level: str = "INFO"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def insforge_enabled(self) -> bool:
        return bool(self.insforge_url.strip())

    @property
    def ai_enabled(self) -> bool:
        return bool(self.openrouter_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
