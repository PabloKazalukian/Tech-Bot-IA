from functools import lru_cache

from app.ai.base_provider import BaseAIProvider
from app.ai.fallback_provider import FallbackProvider
from app.ai.groq_provider import GroqProvider
from app.config import settings

# Registrar aca nuevos proveedores cuando se agreguen (openai, anthropic, etc.)
_PROVIDERS: dict[str, type[BaseAIProvider]] = {
    "groq": GroqProvider,
}


def _build_provider_chain() -> list[tuple[str, BaseAIProvider]]:
    """Construye la cadena ordenada de proveedores.

    Por ahora: solo el proveedor configurado en AI_PROVIDER.
    Para agregar un segundo proveedor de fallback, agregar una entrada
    adicional aca (ej. ("openai", OpenAIProvider())).
    """
    primary_name = settings.AI_PROVIDER
    provider_cls = _PROVIDERS.get(primary_name)
    if not provider_cls:
        raise ValueError(
            f"Proveedor de IA '{primary_name}' no soportado. "
            f"Disponibles: {list(_PROVIDERS.keys())}"
        )
    return [(primary_name, provider_cls())]


@lru_cache
def get_ai_provider() -> BaseAIProvider:
    chain = _build_provider_chain()
    if len(chain) == 1:
        return chain[0][1]
    return FallbackProvider(chain)
