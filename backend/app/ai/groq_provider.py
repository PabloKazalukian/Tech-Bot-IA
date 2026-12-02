from collections.abc import AsyncIterator

from langchain_core.messages import BaseMessage
from langchain_groq import ChatGroq

from app.ai.base_provider import AIResponse, BaseAIProvider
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

    async def agenerate(self, messages: list[BaseMessage]) -> AIResponse:
        response = await self._llm.ainvoke(messages)
        
        # Extraer usage de la respuesta de Groq/LangChain
        input_tokens = 0
        output_tokens = 0
        if hasattr(response, 'response_metadata') and response.response_metadata:
            usage = response.response_metadata.get('token_usage', {})
            input_tokens = usage.get('prompt_tokens', 0)
            output_tokens = usage.get('completion_tokens', 0)
        
        # Calcular costo estimado (Groq pricing: aprox $0.0002/1K input, $0.0006/1K output para Llama 3)
        # Estos valores son aproximados; ajustar según modelo real
        cost_usd = (input_tokens * 0.0002 / 1000) + (output_tokens * 0.0006 / 1000)
        
        return AIResponse(
            content=response.content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            provider="groq",
            model=settings.GROQ_MODEL,
        )

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[str]:
        """Streaming simple - para usage real en streaming se necesita implementación más compleja."""
        collected = []
        async for chunk in self._llm.astream(messages):
            content = chunk.content
            if isinstance(content, str):
                collected.append(content)
                yield content
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        text = block.get("text", "")
                        collected.append(text)
                        yield text
        
        # Nota: En streaming real, el usage vendría en el último chunk o en metadata separada.
        # Para simplicidad, este proveedor no retorna usage en streaming.
        # El chat_service usará agenerate para obtener usage completo.
