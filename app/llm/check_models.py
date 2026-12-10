"""CLI helper to verify live Gemini Flash models via models.list()."""

import sys

from app.config import get_settings
from app.llm.gemini import GeminiClient


def main() -> int:
    settings = get_settings()
    if not settings.gemini_api_key:
        print("GEMINI_API_KEY não configurada no .env.")
        return 1
    client = GeminiClient()
    models = client.list_models()
    print(f"Modelo configurado: {settings.gemini_model}")
    print("Modelos Flash disponíveis na conta:")
    for m in models:
        marker = " <-- ativo" if m == settings.gemini_model else ""
        print(f"  - {m}{marker}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
