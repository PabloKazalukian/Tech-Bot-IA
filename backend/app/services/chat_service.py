import asyncio
import logging
import uuid
from datetime import datetime, timezone
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.base_provider import AIResponse, StreamChunk
from app.ai.concurrency_guard import acquire_ai_slot, release_ai_slot
from app.ai.provider_factory import get_ai_provider
from app.config import settings
from app.core.prompt_controller import prepare_user_prompt
from app.core.rate_limiter import _reset_daily_counter_if_needed
from app.models.conversation import Conversation
from app.models.message import Message, MessageRole
from app.models.usage import MessageUsage
from app.models.user import User
from app.schemas.schemas import MessageIn, MessageOut
from fastapi import HTTPException, status

logger = logging.getLogger(__name__)


class ChatService:
    """Capa de servicio para lógica de chat.
    
    Unifica: flujo JSON (send_message) y flujo streaming (send_message_stream).
    Elimina duplicación de _verify_ai_response / _verify_stream_response.
    
    Escalabilidad (Fase 1):
    - Reserva de cuota atómica (UPDATE ... RETURNING) + commit ANTES de llamar al LLM
    - LLM se ejecuta SIN transacción abierta ni row locks
    - Persistencia en transacción NUEVA tras respuesta de IA
    - Rollback de cuota si falla el LLM
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    # ------------------------------------------------------------------ #
    # Helpers de transacciones y cuotas
    # ------------------------------------------------------------------ #
    async def _lock_conversation_for_iterations(
        self, conversation_id: uuid.UUID, current_user: User
    ) -> Conversation:
        """Row lock SOLO sobre conversation para verificar iteraciones.
        
        NO bloquea user (messages_sent_today se reserva atómicamente).
        """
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

        # Verificar límite de iteraciones por conversación (con lock)
        if conversation.iterations_used >= settings.MAX_ITERATIONS_PER_CONVERSATION:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Esta conversación alcanzó el límite de "
                    f"{settings.MAX_ITERATIONS_PER_CONVERSATION} intercambios. "
                    "Iniciá una nueva conversación."
                ),
            )
        return conversation

    async def validate_and_reserve_quota(
        self, conversation_id: uuid.UUID, current_user: User
    ) -> tuple[Conversation, User]:
        """Validación previa para streaming: lock conversation + check iteraciones + reserva cuota.
        
        Se llama ANTES de crear el StreamingResponse para poder devolver 404/429 como HTTP status.
        Lanza HTTPException si falla (404, 429).
        
        Returns: (conversation, user) con cuota ya reservada y commit hecho.
        """
        # 1. Lock conversation + check iteraciones
        conversation = await self._lock_conversation_for_iterations(conversation_id, current_user)
        
        # 2. Reserva atómica de cuota (commit interno)
        user = await self._reserve_quota_atomic(current_user.id)
        
        return conversation, user

    async def _reserve_quota_atomic(self, user_id: uuid.UUID) -> User:
        """Reserva 1 cuota diaria atómicamente y devuelve el user fresco.
        
        Hace UPDATE users SET messages_sent_today = messages_sent_today + 1
        WHERE id = :uid AND messages_sent_today < :limit RETURNING id
        
        Lanza HTTPException 429 si se alcanzó el límite.
        Returns user fresco con la cuota ya incrementada.
        """
        # Primero obtener user fresco para verificar límite y reset diario
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one()
        
        # Reset diario si cambió el día UTC (en Python, no en DB)
        _reset_daily_counter_if_needed(user)
        
        limit = user.daily_message_limit
        if user.messages_sent_today >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Límite de {limit} mensajes diarios "
                    "alcanzado. Volvé a intentar mañana."
                ),
            )

        # UPDATE atómico con RETURNING - evita race condition sin row lock prolongado
        result = await self.db.execute(
            text("""
                UPDATE users 
                SET messages_sent_today = messages_sent_today + 1 
                WHERE id = :uid AND messages_sent_today < :limit 
                RETURNING id
            """),
            {"uid": user_id, "limit": limit},
        )
        reserved = result.scalar_one_or_none() is not None
        
        if not reserved:
            # Race condition: otra request ganó la cuota
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Límite de {limit} mensajes diarios "
                    "alcanzado. Volvé a intentar mañana."
                ),
            )
        
        # Commit inmediato: libera conexión y locks
        await self.db.commit()
        # Recargar user fresco tras el commit
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one()
        
        return user

    async def _rollback_quota(self, user: User) -> None:
        """Revierte la reserva de cuota (decrementa messages_sent_today).
        
        Se llama en una transacción NUEVA si el LLM falla.
        """
        await self.db.execute(
            text("UPDATE users SET messages_sent_today = messages_sent_today - 1 WHERE id = :uid"),
            {"uid": user.id},
        )
        await self.db.commit()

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
        # user.messages_sent_today YA fue incrementado en _reserve_quota_atomic
        # No lo incrementamos aquí de nuevo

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
        # 1. Validación previa + reserva atómica de cuota
        conversation, user = await self.validate_and_reserve_quota(conversation_id, current_user)

        # 2. LLM SIN transacción (conexión libre, sin locks)
        try:
            user_message, assistant_message, ai_response = await self._process_user_prompt(
                conversation, payload.content, user
            )
        except Exception:
            # 3. Rollback de cuota en transacción NUEVA
            await self._rollback_quota(user)
            raise

        # 4. Persistir en transacción NUEVA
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
        """Generador de eventos SSE para streaming real.
        
        Yields:
            dict: eventos tipo meta, token, done, error
            
        Nota: conversation y user deben venir pre-validados (via validate_and_reserve_quota)
        para que el router pueda devolver 404/429 ANTES de abrir el stream.
        """
        # conversation y user ya vienen validados y con cuota reservada
        if conversation is None or user is None:
            raise RuntimeError("send_message_stream requiere conversation y user pre-validados")

        user_message_id = uuid.uuid4()
        assistant_message_id = uuid.uuid4()

        # 1. Preparar prompt (sanitiza + valida + guardrail + historial)
        try:
            clean_text, raw_text, was_suspicious, history = await prepare_user_prompt(
                conversation, payload.content, self.db, user
            )
        except HTTPException as exc:
            # Rollback cuota si falla validación/guardrail
            await self._rollback_quota(user)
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

        # 3. Streaming REAL con semáforo de concurrencia
        collected_content = []
        final_ai_response: AIResponse | None = None
        # Se libera en `finally` SIEMPRE (éxito, error o cancelación), una sola vez.
        # Si `acquire_ai_slot` falla (503) el flag queda False y no se libera de más.
        slot_acquired = False

        try:
            await acquire_ai_slot()
            slot_acquired = True
            provider = get_ai_provider()

            # Streaming real token a token
            async for chunk in provider.astream(history):
                if isinstance(chunk, StreamChunk):
                    if chunk.content:
                        collected_content.append(chunk.content)
                        yield {"type": "token", "content": chunk.content}

                    # Último chunk con usage
                    if chunk.is_final:
                        final_ai_response = AIResponse(
                            content="".join(collected_content),
                            input_tokens=chunk.input_tokens or 0,
                            output_tokens=chunk.output_tokens or 0,
                            cost_usd=chunk.cost_usd or 0.0,
                            provider="groq",
                            model=settings.GROQ_MODEL,
                        )
                else:
                    # Compatibilidad: proveedores antiguos que yield str
                    collected_content.append(chunk)
                    yield {"type": "token", "content": chunk}

            # Verificar que hubo respuesta
            if not collected_content:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="La IA no generó una respuesta válida. Intenta de nuevo.",
                )

            ai_text = self._verify_ai_response("".join(collected_content))

        except asyncio.CancelledError:
            # Cliente se desconectó mid-stream (cerró browser, red falló).
            # Decisión (Fase 2): NO persistir la respuesta parcial. Se devuelve la
            # cuota para que el usuario pueda reintentar sin penalización.
            logger.info(
                "Stream cancelado por desconexión cliente "
                "(conversation=%s, user=%s, tokens_emitidos=%d)",
                conversation.id,
                user.id,
                len(collected_content),
            )
            try:
                await self._rollback_quota(user)
            except asyncio.CancelledError:
                # Cancelación re-entregada durante el cleanup: best-effort
                logger.warning(
                    "Rollback de cuota interrumpido por cancelación repetida "
                    "(conversation=%s, user=%s)",
                    conversation.id,
                    user.id,
                )
            raise  # Re-raise para que ASGI cierre la conexión correctamente
        except Exception as exc:
            logger.warning(
                "Stream falló para conversation=%s: %s", conversation.id, exc
            )
            # Rollback cuota en transacción NUEVA
            await self._rollback_quota(user)
            yield {
                "type": "error",
                "detail": "El proveedor de IA no respondió correctamente. Intenta de nuevo.",
            }
            return
        finally:
            if slot_acquired:
                release_ai_slot()

        # 4. Persistir y contador (con usage) en transacción NUEVA
        assistant_message.content = ai_text
        
        # Si no hay usage del streaming, usar agenerate para obtenerlo
        if final_ai_response is None or final_ai_response.input_tokens == 0:
            try:
                provider = get_ai_provider()
                full_response = await provider.agenerate(history)
                final_ai_response = AIResponse(
                    content=ai_text,
                    input_tokens=full_response.input_tokens,
                    output_tokens=full_response.output_tokens,
                    cost_usd=full_response.cost_usd,
                    provider="groq",
                    model=settings.GROQ_MODEL,
                )
            except Exception:
                # Si falla, persistir sin usage
                final_ai_response = AIResponse(
                    content=ai_text,
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=0.0,
                    provider="groq",
                    model=settings.GROQ_MODEL,
                )

        iterations_used, iterations_remaining = await self._persist_and_count(
            conversation, user, user_message, assistant_message, final_ai_response
        )

        # 5. Evento done final
        yield {
            "type": "done",
            "user_message": MessageOut.model_validate(user_message).model_dump(mode="json"),
            "assistant_message": MessageOut.model_validate(assistant_message).model_dump(mode="json"),
            "iterations_used": iterations_used,
            "iterations_remaining": iterations_remaining,
        }