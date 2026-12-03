import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.base_provider import AIResponse
from app.ai.concurrency_guard import acquire_ai_slot, release_ai_slot
from app.ai.provider_factory import get_ai_provider
from app.config import settings
from app.core.prompt_controller import prepare_user_prompt
from app.core.rate_limiter import check_message_limits
from app.models.conversation import Conversation
from app.models.message import Message, MessageRole
from app.models.usage import MessageUsage
from app.models.user import User
from app.schemas.schemas import MessageIn, MessageOut
from fastapi import HTTPException, status


class ChatService:
    """Capa de servicio para lógica de chat.
    
    Unifica: flujo JSON (send_message) y flujo streaming (send_message_stream).
    Elimina duplicación de _verify_ai_response / _verify_stream_response.
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def lock_conversation_and_user(
        self, conversation_id: uuid.UUID, current_user: User
    ) -> tuple[Conversation, User]:
        """Row lock sobre conversation y user para evitar carrera en rate limit."""
        result = await self.db.execute(
            select(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.user_id == current_user.id,
            )
            .with_for_update()
        )
        conversation = result.scalar_one_or_none()
        if not conversation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Conversación no encontrada"
            )

        result = await self.db.execute(
            select(User).where(User.id == current_user.id).with_for_update()
        )
        user = result.scalar_one()

        check_message_limits(user, conversation)
        return conversation, user

    @staticmethod
    def _verify_ai_response(text: str) -> str:
        """Chequeo mínimo de la respuesta de la IA antes de guardarla/mostrarla.
        
        Único punto de verificación (usado por ambos flujos: JSON y streaming).
        """
        if not text or not text.strip():
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="La IA no generó una respuesta válida. Intenta de nuevo.",
            )
        return text.strip()

    async def _persist_and_count(
        self,
        conversation: Conversation,
        user: User,
        user_message: Message,
        assistant_message: Message,
        ai_response: AIResponse | None = None,
    ) -> tuple[int, int]:
        """Persiste mensajes y actualiza contadores. Devuelve (iterations_used, iterations_remaining).
        
        Si se proporciona ai_response, también persiste MessageUsage con tokens y costo.
        """
        conversation.iterations_used += 1
        user.messages_sent_today += 1

        # Primero persistir los mensajes para asegurar que tengan IDs generados
        self.db.add_all([user_message, assistant_message, conversation, user])
        await self.db.flush()  # Flush para generar IDs de los mensajes
        
        objects_to_persist = [conversation, user]
        
        # Persistir usage si hay respuesta de IA con tokens
        if ai_response:
            usage = MessageUsage(
                user_id=user.id,
                conversation_id=conversation.id,
                message_id=assistant_message.id,  # Ahora garantizado que existe tras flush
                provider=ai_response.provider if hasattr(ai_response, 'provider') else "groq",
                model=ai_response.model if hasattr(ai_response, 'model') else "unknown",
                input_tokens=ai_response.input_tokens,
                output_tokens=ai_response.output_tokens,
                cost_usd=ai_response.cost_usd,
            )
            objects_to_persist.append(usage)

        self.db.add_all(objects_to_persist)
        await self.db.commit()
        await self.db.refresh(user_message)
        await self.db.refresh(assistant_message)

        remaining = settings.MAX_ITERATIONS_PER_CONVERSATION - conversation.iterations_used
        return conversation.iterations_used, max(remaining, 0)

    # ------------------------------------------------------------------ #
    # Flujo JSON (respuesta completa)
    # ------------------------------------------------------------------ #
    async def send_message(
        self, conversation_id: uuid.UUID, payload: MessageIn, current_user: User
    ) -> tuple[Message, Message, int, int]:
        """Procesa mensaje completo (no streaming). Devuelve (user_msg, assistant_msg, iterations_used, iterations_remaining)."""
        conversation, user = await self.lock_conversation_and_user(
            conversation_id, current_user
        )

        user_message, assistant_message, ai_response = await self._process_user_prompt(
            conversation, payload.content, user
        )

        iterations_used, iterations_remaining = await self._persist_and_count(
            conversation, user, user_message, assistant_message, ai_response
        )

        return user_message, assistant_message, iterations_used, iterations_remaining

    async def _process_user_prompt(
        self, conversation: Conversation, raw_text: str, user: User
    ) -> tuple[Message, Message, AIResponse]:
        """Pipeline completo: sanitiza → valida → IA → verifica → prepara mensajes (sin persistir).
        
        Retorna: (user_message, assistant_message, ai_response_con_usage)
        """
        clean_text, raw_text, was_suspicious, history = await prepare_user_prompt(
            conversation, raw_text, self.db, user
        )

        try:
            provider = get_ai_provider()
            ai_response: AIResponse = await provider.agenerate(history)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="El proveedor de IA no respondió correctamente. Intenta de nuevo.",
            ) from exc

        ai_text = self._verify_ai_response(ai_response.content)

        user_message = Message(
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content=clean_text,
            raw_content=raw_text if was_suspicious or raw_text != clean_text else None,
        )
        assistant_message = Message(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=ai_text,
        )

        return user_message, assistant_message, ai_response

    # ------------------------------------------------------------------ #
    # Flujo Streaming (SSE)
    # ------------------------------------------------------------------ #
    async def send_message_stream(
        self,
        conversation_id: uuid.UUID,
        payload: MessageIn,
        current_user: User,
        *,
        conversation: Conversation | None = None,
        user: User | None = None,
    ):
        """Generador de eventos SSE para streaming.
        
        Yields:
            dict: eventos tipo meta, token, done, error
        """
        if conversation is None or user is None:
            conversation, user = await self.lock_conversation_and_user(
                conversation_id, current_user
            )

        user_message_id = uuid.uuid4()
        assistant_message_id = uuid.uuid4()

        # 1. Preparar prompt (sanitiza + valida + guardrail + historial)
        try:
            clean_text, raw_text, was_suspicious, history = await prepare_user_prompt(
                conversation, payload.content, self.db, user
            )
        except HTTPException as exc:
            yield {"type": "error", "detail": exc.detail}
            return

        user_message = Message(
            id=user_message_id,
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content=clean_text,
            raw_content=raw_text if was_suspicious or raw_text != clean_text else None,
        )
        assistant_message = Message(
            id=assistant_message_id,
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
        )

        # 2. Evento meta inicial
        yield {
            "type": "meta",
            "conversation_id": str(conversation.id),
            "user_message_id": str(user_message_id),
            "assistant_message_id": str(assistant_message_id),
        }

        # 3. Obtener respuesta completa con usage (para persistir MessageUsage)
        #    y luego hacer streaming del contenido
        ai_response: AIResponse
        try:
            provider = get_ai_provider()
            ai_response = await provider.agenerate(history)
            ai_text = self._verify_ai_response(ai_response.content)
        except Exception as exc:
            await self.db.rollback()
            yield {
                "type": "error",
                "detail": "El proveedor de IA no respondió correctamente. Intenta de nuevo.",
            }
            return

        # 4. Streaming de tokens (simulado desde respuesta completa)
        #    Nota: Para streaming real con usage, el proveedor debería soportar
        #    usage en el último chunk. Aquí usamos la respuesta completa.
        for piece in [ai_text[i:i+10] for i in range(0, len(ai_text), 10)]:
            yield {"type": "token", "content": piece}

        # 5. Persistir y contador (con usage)
        assistant_message.content = ai_text
        iterations_used, iterations_remaining = await self._persist_and_count(
            conversation, user, user_message, assistant_message, ai_response
        )

        # 6. Evento done final
        yield {
            "type": "done",
            "user_message": MessageOut.model_validate(user_message).model_dump(mode="json"),
            "assistant_message": MessageOut.model_validate(assistant_message).model_dump(mode="json"),
            "iterations_used": iterations_used,
            "iterations_remaining": iterations_remaining,
        }