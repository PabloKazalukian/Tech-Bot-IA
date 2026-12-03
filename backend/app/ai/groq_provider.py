from collections.abc import AsyncIterator

from langchain_core.messages import BaseMessage
from langchain_groq import ChatGroq

from app.ai.base_provider import AIResponse, BaseAIProvider, StreamChunk
from app.config import settings


class GroqProvider(BaseAIProvider):
    def __init__(self) -> None:
        self._llm = ChatGroq(
            api_key=settings.GROQ_API_KEY,
            model=settings.GROQ_MODEL,
            temperature=0.4,
            max_tokens=settings.GROQ_MAX_TOKENS,
            max_retries=2,
            request_timeout=30,
            streaming=True,  # Habilitar streaming nativo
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

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[StreamChunk]:
        """Streaming real con token usage en el último chunk.
        
        Groq/LangChain devuelve el usage en el response_metadata del último chunk
        cuando se usa streaming=True.
        """
        collected_content = []
        final_usage = None
        
        async for chunk in self._llm.astream(messages):
            content = chunk.content
            
            if isinstance(content, str):
                if content:
                    collected_content.append(content)
                    yield StreamChunk(content=content, is_final=False)
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        text = block.get("text", "")
                        if text:
                            collected_content.append(text)
                            yield StreamChunk(content=text, is_final=False)
            
            # Verificar si este chunk tiene usage (último chunk en streaming)
            if hasattr(chunk, 'response_metadata') and chunk.response_metadata:
                usage = chunk.response_metadata.get('token_usage')
                if usage:
                    final_usage = usage
        
        # Último chunk con usage
        if final_usage:
            input_tokens = final_usage.get('prompt_tokens', 0)
            output_tokens = final_usage.get('completion_tokens', 0)
            cost_usd = (input_tokens * 0.0002 / 1000) + (output_tokens * 0.0006 / 1000)
            yield StreamChunk(
                content="",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost_usd,
                is_final=True,
            )
        else:
            # Fallback: si no hay usage en streaming, estimar basado en contenido
            full_content = "".join(collected_content)
            # Estimación rough: ~4 chars por token para output
            estimated_output = len(full_content) // 4
            yield StreamChunk(
                content="",
                input_tokens=0,  # No podemos saber input tokens en streaming sin metadata
                output_tokens=estimated_output,
                cost_usd=estimated_output * 0.0006 / 1000,
                is_final=True,
            )
