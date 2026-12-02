import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.concurrency_guard import acquire_ai_slot, release_ai_slot
from app.ai.provider_factory import get_ai_provider
from app.config import settings
from app.core.prompt_controller import prepare_user_prompt
from app.core.rate_limiter import check_message_limits
from app.models.conversation import Conversation
from app.models.message import Message, MessageRole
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

    async def _lock_conversation_and_user(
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
    ) -> tuple[int, int]:
        """Persiste mensajes y actualiza contadores. Devuelve (iterations_used, iterations_remaining)."""
        conversation.iterations_used += 1
        user.messages_sent_today += 1

        self.db.add_all([user_message, assistant_message, conversation, user])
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
        conversation, user = await self._lock_conversation_and_user(
            conversation_id, current_user
        )

        user_message, assistant_message = await self._process_user_prompt(
            conversation, payload.content, user
        )

        iterations_used, iterations_remaining = await self._persist_and_count(
            conversation, user, user_message, assistant_message
        )

        return user_message, assistant_message, iterations_used, iterations_remaining

    async def _process_user_prompt(
        self, conversation: Conversation, raw_text: str, user: User
    ) -> tuple[Message, Message]:
        """Pipeline completo: sanitiza → valida → IA → verifica → prepara mensajes (sin persistir)."""
        clean_text, raw_text, was_suspicious, history = await prepare_user_prompt(
            conversation, raw_text, self.db, user
        )

        try:
            provider = get_ai_provider()
            ai_text = await provider.agenerate(history)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="El proveedor de IA no respondió correctamente. Intenta de nuevo.",
            ) from exc

        ai_text = self._verify_ai_response(ai_text)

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

        return user_message, assistant_message

    # ------------------------------------------------------------------ #
    # Flujo Streaming (SSE)
    # ------------------------------------------------------------------ #
    async def send_message_stream(
        self, conversation_id: uuid.UUID, payload: MessageIn, current_user: User
    ):
        """Generador de eventos SSE para streaming.
        
        Yields:
            dict: eventos tipo meta, token, done, error
        """
        conversation, user = await self._lock_conversation_and_user(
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

        # 3. Streaming de tokens
        collected: list[str] = []
        try:
            await acquire_ai_slot()
            try:
                provider = get_ai_provider()
                async for piece in provider.astream(history):
                    if not piece:
                        continue
                    collected.append(piece)
                    yield {"type": "token", "content": piece}
            finally:
                release_ai_slot()

            ai_text = self._verify_ai_response("".join(collected))
        except Exception:
            await self.db.rollback()
            yield {
                "type": "error",
                "detail": "El proveedor de IA no respondió correctamente. Intenta de nuevo.",
            }
            return

        # 4. Persistir y contador
        assistant_message.content = ai_text
        iterations_used, iterations_remaining = await self._persist_and_count(
            conversation, user, user_message, assistant_message
        )

        # 5. Evento done final
        yield {
            "type": "done",
            "user_message": MessageOut.model_validate(user_message).model_dump(mode="json"),
            "assistant_message": MessageOut.model_validate(assistant_message).model_dump(mode="json"),
            "iterations_used": iterations_used,
            "iterations_remaining": iterations_remaining,
        }