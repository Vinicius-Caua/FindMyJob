"""Provider-agnostic LLM client interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Type, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMResult:
    """Standardized response returned by any LLM provider implementation."""

    parsed: BaseModel
    raw_text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


class LLMTransientError(RuntimeError):
    """Raised on temporary provider errors (429 / 5xx) after retries."""


class LLMClient(ABC):
    """Abstract interface allowing provider swap (Gemini, Ollama, etc.)."""

    @abstractmethod
    def generate_structured(
        self,
        prompt: str,
        response_schema: Type[T],
        max_output_tokens: int = 1200,
        temperature: float = 0.2,
    ) -> LLMResult:
        """Generate structured JSON validated against response_schema."""

    @abstractmethod
    def list_models(self) -> List[str]:
        """List available models from the provider."""
