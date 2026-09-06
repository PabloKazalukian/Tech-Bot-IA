import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.concurrency_guard import acquire_ai_slot, release_ai_slot
from app.ai.provider_factory import get_ai_provider
from app.auth.dependencies import get_current_user
from app.config import settings
from app.core.prompt_controller import prepare_user_prompt, process_user_prompt
from app.core.rate_limiter import check_message_limits
from app.database import get_db
from app.models.conversation import Conversation
from app.models.message import Message, MessageRole
from app.models.user import User
from app.schemas.schemas import (
    ChatResponse,
    MessageIn,
    MessageOut,
)

router = APIRouter(prefix="/conversations", tags=["chat"])


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _lock_conversation_and_user(
    conversation_id: uuid.UUID,
    current_user: User,
    db: AsyncSession,
) -> tuple[Conversation, User]:
    """Row lock sobre conversation y user para evitar la carrera de peticiones
    simultaneas que pasarian el chequeo del rate limit a la vez."""
    result = await db.execute(
        select(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user.id,
        )
        .with_for_update()
    )
    conversation = result.scalar_one_or_none()
    if not conversation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversacion no encontrada")

    result = await db.execute(
        select(User).where(User.id == current_user.id).with_for_update()
    )
    user = result.scalar_one()

    check_message_limits(user, conversation)
    return conversation, user


@router.post("/{conversation_id}/messages", response_model=ChatResponse)
async def send_message(
    conversation_id: uuid.UUID,
    payload: MessageIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conversation, user = await _lock_conversation_and_user(conversation_id, current_user, db)

    user_msg, assistant_msg = await process_user_prompt(conversation, payload.content, db, user)

    remaining = settings.MAX_ITERATIONS_PER_CONVERSATION - conversation.iterations_used
    return ChatResponse(
        user_message=user_msg,
        assistant_message=assistant_msg,
        iterations_used=conversation.iterations_used,
        iterations_remaining=max(remaining, 0),
    )


@router.post("/{conversation_id}/messages/stream")
async def send_message_stream(
    conversation_id: uuid.UUID,
    payload: MessageIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Variante streaming (SSE). El primer evento trae los ids, luego un evento por
    fragmento de la IA y al final el mensaje persistido con los contadores. Si algo
    falla se emite un evento `error` y la transaccion se revierte (no se cobra)."""
    conversation, user = await _lock_conversation_and_user(conversation_id, current_user, db)

    user_message_id = uuid.uuid4()
    assistant_message_id = uuid.uuid4()

    async def event_source():
        try:
            clean_text, raw_text, was_suspicious, history = await prepare_user_prompt(
                conversation, payload.content, db, user
            )
        except HTTPException as exc:
            yield _sse({"type": "error", "detail": exc.detail})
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

        yield _sse(
            {
                "type": "meta",
                "conversation_id": str(conversation.id),
                "user_message_id": str(user_message_id),
                "assistant_message_id": str(assistant_message_id),
            }
        )

        collected: list[str] = []
        try:
            await acquire_ai_slot()
            try:
                provider = get_ai_provider()
                async for piece in provider.astream(history):
                    if not piece:
                        continue
                    collected.append(piece)
                    yield _sse({"type": "token", "content": piece})
            finally:
                release_ai_slot()
            ai_text = _verify_stream_response("".join(collected))
        except Exception as exc:  # noqa: BLE001 - proveedor o stream roto
            await db.rollback()
            yield _sse(
                {
                    "type": "error",
                    "detail": "El proveedor de IA no respondio correctamente. Intenta de nuevo.",
                }
            )
            return

        assistant_message.content = ai_text

        # solo se incrementa si la IA respondio correctamente
        conversation.iterations_used += 1
        user.messages_sent_today += 1

        db.add_all([user_message, assistant_message, conversation, user])
        await db.commit()
        await db.refresh(user_message)
        await db.refresh(assistant_message)

        remaining = settings.MAX_ITERATIONS_PER_CONVERSATION - conversation.iterations_used
        yield _sse(
            {
                "type": "done",
                "user_message": MessageOut.model_validate(user_message).model_dump(mode="json"),
                "assistant_message": MessageOut.model_validate(assistant_message).model_dump(mode="json"),
                "iterations_used": conversation.iterations_used,
                "iterations_remaining": max(remaining, 0),
            }
        )

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _verify_stream_response(text: str) -> str:
    """Chequeo minimo de la respuesta streamed antes de guardarla/mostrarla."""
    if not text or not text.strip():
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="La IA no genero una respuesta valida. Intenta de nuevo.",
        )
    return text.strip()