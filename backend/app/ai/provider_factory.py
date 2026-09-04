from functools import lru_cache

from app.ai.base_provider import BaseAIProvider
from app.ai.groq_provider import GroqProvider
from app.config import settings

# Registrar aca nuevos proveedores cuando se agreguen (openai, anthropic, etc.)
_PROVIDERS: dict[str, type[BaseAIProvider]] = {
    "groq": GroqProvider,
}


@lru_cache
def get_ai_provider() -> BaseAIProvider:
    provider_cls = _PROVIDERS.get(settings.AI_PROVIDER)
    if not provider_cls:
        raise ValueError(
            f"Proveedor de IA '{settings.AI_PROVIDER}' no soportado. "
            f"Disponibles: {list(_PROVIDERS.keys())}"
        )
    return provider_cls()
