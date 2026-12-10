"""Google Gemini LLMClient implementation using google-genai SDK."""

import time
from typing import List, Optional, Type, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

from app.config import get_settings
from app.llm.client import LLMClient, LLMResult, LLMTransientError

T = TypeVar("T", bound=BaseModel)


def _is_retryable_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int) and (code == 429 or 500 <= code < 600):
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ["429", "500", "502", "503", "504", "rate limit", "resource_exhausted", "unavailable"])


class GeminiClient(LLMClient):
    """Gemini API client with structured JSON schema output and 429/5xx retry."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        max_retries: int = 3,
        sleep_fn=time.sleep,
    ):
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model = model or settings.gemini_model
        self.max_retries = max_retries
        self.sleep_fn = sleep_fn
        self._client = genai.Client(api_key=self.api_key) if self.api_key else None

    def _require_client(self) -> genai.Client:
        if not self.api_key or self._client is None:
            raise ValueError("GEMINI_API_KEY não configurada no arquivo .env.")
        return self._client

    def generate_structured(
        self,
        prompt: str,
        response_schema: Type[T],
        max_output_tokens: int = 1200,
        temperature: float = 0.2,
    ) -> LLMResult:
        client = self._require_client()
        config = types.GenerateContentConfig(
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_mime_type="application/json",
            response_schema=response_schema,
        )

        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            start = time.monotonic()
            try:
                resp = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=config,
                )
                latency_ms = int((time.monotonic() - start) * 1000)
                raw_text = resp.text or "{}"
                parsed = resp.parsed if getattr(resp, "parsed", None) is not None else response_schema.model_validate_json(raw_text)
                if not isinstance(parsed, response_schema):
                    parsed = response_schema.model_validate(parsed)

                usage = getattr(resp, "usage_metadata", None)
                in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
                out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
                return LLMResult(
                    parsed=parsed,
                    raw_text=raw_text,
                    model=self.model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=latency_ms,
                )
            except (genai_errors.APIError, Exception) as exc:
                last_exc = exc
                if _is_retryable_error(exc) and attempt < self.max_retries - 1:
                    self.sleep_fn(0.8 * (2 ** attempt))
                    continue
                if _is_retryable_error(exc):
                    raise LLMTransientError(
                        "A API do Gemini retornou erro temporário (429/5xx) após 3 tentativas. Tente novamente em instantes."
                    ) from exc
                raise

        raise LLMTransientError("Falha ao chamar Gemini.") from last_exc

    def list_models(self) -> List[str]:
        client = self._require_client()
        models: List[str] = []
        for m in client.models.list():
            name = getattr(m, "name", "") or ""
            clean = name.replace("models/", "")
            if "flash" in clean.lower():
                models.append(clean)
        return sorted(models)
