from collections.abc import AsyncIterator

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

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[str]:
        async for chunk in self._llm.astream(messages):
            content = chunk.content
            if isinstance(content, str):
                yield content
            elif isinstance(content, list):
                # formato multimodal: solo tomamos los bloques de texto
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        yield block.get("text", "")
