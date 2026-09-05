from langchain_core.messages import BaseMessage
from langchain_groq import ChatGroq

from app.ai.base_provider import BaseAIProvider
from app.config import settings


class GroqProvider(BaseAIProvider):
    def __init__(self) -> None:
        self._llm = ChatGroq(
            api_key=settings.GROQ_API_KEY,
            model=settings.GROQ_MODEL,
            temperature=0.4,
            max_retries=2,
            request_timeout=30,
        )

    async def agenerate(self, messages: list[BaseMessage]) -> str:
        response = await self._llm.ainvoke(messages)
        return response.content
