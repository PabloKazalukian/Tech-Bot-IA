from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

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


class BaseAIProvider(ABC):
    """
    Contrato que debe cumplir cualquier proveedor de IA (Groq, OpenAI, Anthropic, etc.)
    para poder ser usado por el prompt controller sin cambiar el resto del sistema.
    """

    @abstractmethod
    async def agenerate(self, messages: list[BaseMessage]) -> AIResponse:
        """Recibe el historial de mensajes en formato LangChain y devuelve AIResponse con contenido y tokens."""
        raise NotImplementedError

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[str]:
        """Recibe el historial y devuelve la respuesta token a token.

        La implementacion por defecto consume `agenerate` en un solo chunk; los
        proveedores que soporten streaming real pueden sobreescribirlo.
        Nota: Para streaming con token usage, sobreescribir este método y devolver
        un objeto que incluya el usage final.
        """
        response = await self.agenerate(messages)
        yield response.content
