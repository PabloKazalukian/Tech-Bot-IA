import json
import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.schemas.schemas import ChatResponse, MessageIn, MessageOut
from app.services import ChatService

router = APIRouter(prefix="/conversations", tags=["chat"])


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def get_chat_service(db: AsyncSession = Depends(get_db)) -> ChatService:
    return ChatService(db)


@router.post("/{conversation_id}/messages", response_model=ChatResponse)
async def send_message(
    conversation_id: uuid.UUID,
    payload: MessageIn,
    current_user=Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
):
    """Envía mensaje y devuelve respuesta completa (JSON)."""
    user_msg, assistant_msg, iterations_used, iterations_remaining = (
        await chat_service.send_message(conversation_id, payload, current_user)
    )
    return ChatResponse(
        user_message=user_msg,
        assistant_message=assistant_msg,
        iterations_used=iterations_used,
        iterations_remaining=iterations_remaining,
    )


@router.post("/{conversation_id}/messages/stream")
async def send_message_stream(
    conversation_id: uuid.UUID,
    payload: MessageIn,
    current_user=Depends(get_current_user),
    chat_service: ChatService = Depends(get_chat_service),
):
    """Variante streaming (SSE). Eventos: meta → token* → done / error.
    
    Validación previa (ownership, iteraciones, cuota diaria) ANTES de abrir el stream
    para poder devolver 404/429 como HTTP status codes.
    """
    # Validación previa: lock conversation + check iteraciones + reserva atómica cuota
    # Lanza HTTPException 404/429 si falla, ANTES de crear StreamingResponse
    conversation, user = await chat_service.validate_and_reserve_quota(
        conversation_id, current_user
    )

    async def event_source():
        async for event in chat_service.send_message_stream(
            conversation_id, payload, current_user, conversation=conversation, user=user
        ):
            yield _sse(event)

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )