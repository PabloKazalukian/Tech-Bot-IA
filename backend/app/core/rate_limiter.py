from datetime import date

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.conversation import Conversation
from app.models.user import User


def _reset_daily_counter_if_needed(user: User) -> None:
    if user.usage_reset_date != date.today():
        user.usage_reset_date = date.today()
        user.conversations_created_today = 0


async def check_and_register_new_conversation(user: User, db: AsyncSession) -> None:
    """Lanza 429 si el usuario ya alcanzo el limite diario de conversaciones."""
    _reset_daily_counter_if_needed(user)

    if user.conversations_created_today >= settings.MAX_CONVERSATIONS_PER_DAY:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Limite de {settings.MAX_CONVERSATIONS_PER_DAY} conversaciones diarias "
                "alcanzado. Volve a intentar manana."
            ),
        )

    user.conversations_created_today += 1
    db.add(user)


def check_conversation_iterations(conversation: Conversation) -> None:
    """Lanza 429 si la conversacion ya alcanzo su limite de idas y vueltas."""
    if conversation.iterations_used >= settings.MAX_ITERATIONS_PER_CONVERSATION:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Esta conversacion alcanzo el limite de "
                f"{settings.MAX_ITERATIONS_PER_CONVERSATION} intercambios. "
                "Iniciá una nueva conversacion."
            ),
        )
