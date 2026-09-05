from datetime import date

from fastapi import HTTPException, status

from app.config import settings
from app.models.conversation import Conversation
from app.models.user import User


def _reset_daily_counter_if_needed(user: User) -> None:
    if user.usage_reset_date != date.today():
        user.usage_reset_date = date.today()
        user.messages_sent_today = 0


def check_message_limits(user: User, conversation: Conversation) -> None:
    """Lanza 429 si el usuario alcanzo el limite diario de mensajes o la
    conversacion el de iteraciones. Se llama con el row lock ya tomado."""
    _reset_daily_counter_if_needed(user)

    if user.messages_sent_today >= settings.MAX_MESSAGES_PER_DAY:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Limite de {settings.MAX_MESSAGES_PER_DAY} mensajes diarios "
                "alcanzado. Volve a intentar manana."
            ),
        )

    if conversation.iterations_used >= settings.MAX_ITERATIONS_PER_CONVERSATION:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Esta conversacion alcanzo el limite de "
                f"{settings.MAX_ITERATIONS_PER_CONVERSATION} intercambios. "
                "Iniciá una nueva conversacion."
            ),
        )