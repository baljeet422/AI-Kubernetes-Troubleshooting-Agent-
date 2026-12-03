"""LLM Client - OpenRouter chat completions over HTTPX.

- API key and model come from OPENROUTER_API_KEY / OPENROUTER_MODEL (never hardcoded,
  never logged).
- Timeouts on every call.
- Retries with exponential backoff on network errors, 429 and 5xx.
"""

import time

import httpx
from loguru import logger

from app.core.config import settings

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class LLMError(Exception):
    """Raised when the LLM cannot produce an answer. `code` is safe to show to users."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class OpenRouterClient:
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = (api_key if api_key is not None else settings.openrouter_api_key).strip()
        self.model = (model or settings.openrouter_model).strip()
        self.url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"
        self.timeout = httpx.Timeout(settings.llm_timeout_seconds, connect=10.0)
        self.max_retries = max(1, settings.llm_max_retries)

    def chat(self, messages: list[dict], temperature: float = 0.0, max_tokens: int | None = None) -> str:
        max_tokens = max_tokens or settings.llm_max_tokens
        if not self.api_key:
            raise LLMError("missing_api_key", "OPENROUTER_API_KEY is not configured")
        if not self.model:
            raise LLMError("missing_model", "OPENROUTER_MODEL is not configured")

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            # Optional OpenRouter attribution headers
            "HTTP-Referer": "https://github.com/ai-kubernetes-agent",
            "X-Title": "AI Kubernetes Agent",
        }

        last_error: LLMError | None = None
        attempt = 0
        while attempt < self.max_retries:
            attempt += 1
            started = time.monotonic()
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(self.url, json=payload, headers=headers)
            except httpx.TimeoutException:
                last_error = LLMError("timeout", f"OpenRouter did not respond within {settings.llm_timeout_seconds:.0f}s")
            except httpx.HTTPError as exc:
                last_error = LLMError("network_error", f"Could not reach OpenRouter: {type(exc).__name__}")
            else:
                elapsed = int((time.monotonic() - started) * 1000)
                if resp.status_code == 200:
                    content = self._extract_content(resp)
                    logger.info("LLM answered in {} ms (model={}, attempt={})", elapsed, self.model, attempt)
                    return content
                last_error = self._http_error(resp)
                if resp.status_code == 400 and "response_format" in payload:
                    # Some models do not support JSON mode - retry once without it.
                    logger.warning("Model rejected JSON mode, retrying without response_format")
                    payload.pop("response_format")
                    attempt -= 1  # format fallback is not a failed attempt
                    continue
                if resp.status_code not in RETRYABLE_STATUS:
                    break

            if attempt < self.max_retries:
                delay = 2 ** (attempt - 1)
                logger.warning("LLM attempt {} failed ({}), retrying in {}s", attempt, last_error.code, delay)
                time.sleep(delay)

        logger.error("LLM failed: {} - {}", last_error.code, last_error.message)
        raise last_error

    @staticmethod
    def _extract_content(resp: httpx.Response) -> str:
        try:
            body = resp.json()
        except ValueError as exc:
            raise LLMError("bad_response", "OpenRouter returned invalid JSON") from exc
        if body.get("error"):
            raise LLMError("provider_error", str((body["error"] or {}).get("message", "provider error"))[:300])
        choices = body.get("choices") or []
        choice = choices[0] if choices else {}
        content = (choice.get("message") or {}).get("content")
        if choice.get("finish_reason") == "length":
            # Reasoning models can spend the whole output budget on hidden thinking.
            raise LLMError(
                "truncated",
                f"The model ran out of output tokens (limit {settings.llm_max_tokens}) before finishing its answer",
            )
        if not content:
            raise LLMError("empty_response", "The model returned an empty answer")
        return content

    @staticmethod
    def _http_error(resp: httpx.Response) -> LLMError:
        try:
            detail = ((resp.json() or {}).get("error") or {}).get("message", "")
        except ValueError:
            detail = resp.text[:200]
        mapping = {
            401: ("auth_failed", "OpenRouter rejected the API key"),
            402: ("insufficient_credits", "OpenRouter account has insufficient credits"),
            403: ("forbidden", "OpenRouter refused the request"),
            404: ("model_not_found", f"Model '{settings.openrouter_model}' was not found on OpenRouter"),
            429: ("rate_limited", "OpenRouter rate limit reached"),
        }
        code, message = mapping.get(resp.status_code, ("http_error", f"OpenRouter returned HTTP {resp.status_code}"))
        if detail:
            message = f"{message}: {str(detail)[:200]}"
        return LLMError(code, message)
