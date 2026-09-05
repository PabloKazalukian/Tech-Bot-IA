import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.config import settings
from app.core.prompt_controller import process_user_prompt
from app.core.rate_limiter import check_message_limits
from app.database import get_db
from app.models.conversation import Conversation
from app.models.user import User
from app.schemas.schemas import ChatResponse, MessageIn

router = APIRouter(prefix="/conversations", tags=["chat"])


@router.post("/{conversation_id}/messages", response_model=ChatResponse)
async def send_message(
    conversation_id: uuid.UUID,
    payload: MessageIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # row lock sobre conversation y user para evitar la carrera de peticiones
    # simultaneas que pasarian el chequeo del rate limit a la vez.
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

    user_msg, assistant_msg = await process_user_prompt(conversation, payload.content, db, user)

    remaining = settings.MAX_ITERATIONS_PER_CONVERSATION - conversation.iterations_used
    return ChatResponse(
        user_message=user_msg,
        assistant_message=assistant_msg,
        iterations_used=conversation.iterations_used,
        iterations_remaining=max(remaining, 0),
    )