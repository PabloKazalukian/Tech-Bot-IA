from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Union

from langchain_core.messages import BaseMessage


@dataclass
class AIResponse:
    """Respuesta de proveedor de IA con metadatos de uso."""
    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    # Costo en USD (los proveedores pueden no proporcionarlo, se calcula si se tiene pricing)
    cost_usd: float = 0.0
    # Proveedor y modelo (para analytics/facturación)
    provider: str = "groq"
    model: str = "unknown"


@dataclass
class StreamChunk:
    """Chunk de streaming con contenido y usage opcional (en el último chunk)."""
    content: str
    # Solo presente en el último chunk si el proveedor lo soporta
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    is_final: bool = False


class BaseAIProvider(ABC):
    """
    Contrato que debe cumplir cualquier proveedor de IA (Groq, OpenAI, Anthropic, etc.)
    para poder ser usado por el prompt controller sin cambiar el resto del sistema.
    """

    @abstractmethod
    async def agenerate(self, messages: list[BaseMessage]) -> AIResponse:
        """Recibe el historial de mensajes en formato LangChain y devuelve AIResponse con contenido y tokens."""
        raise NotImplementedError

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[Union[str, StreamChunk]]:
        """Recibe el historial y devuelve la respuesta token a token.

        La implementación por defecto consume `agenerate` en un solo chunk; los
        proveedores que soporten streaming real pueden sobreescribirlo.
        
        Para streaming con token usage, sobreescribir este método y yield
        StreamChunk con is_final=True y tokens en el último chunk.
        """
        response = await self.agenerate(messages)
        yield response.content
        # Yield final chunk con usage
        yield StreamChunk(
            content="",
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cost_usd=response.cost_usd,
            is_final=True,
        )
