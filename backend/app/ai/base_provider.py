from abc import ABC, abstractmethod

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
