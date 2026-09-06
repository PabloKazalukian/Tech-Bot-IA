from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from langchain_core.messages import BaseMessage


class BaseAIProvider(ABC):
    """
    Contrato que debe cumplir cualquier proveedor de IA (Groq, OpenAI, Anthropic, etc.)
    para poder ser usado por el prompt controller sin cambiar el resto del sistema.
    """

    @abstractmethod
    async def agenerate(self, messages: list[BaseMessage]) -> str:
        """Recibe el historial de mensajes en formato LangChain y devuelve el texto de respuesta."""
        raise NotImplementedError

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[str]:
        """Recibe el historial y devuelve la respuesta token a token.

        La implementacion por defecto consume `agenerate` en un solo chunk; los
        proveedores que soporten streaming real pueden sobreescribirlo.
        """
        yield await self.agenerate(messages)
