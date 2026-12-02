from datetime import datetime, timezone

from fastapi import HTTPException, status

from app.config import settings
from app.models.conversation import Conversation
from app.models.user import User


def _reset_daily_counter_if_needed(user: User) -> None:
    """Resetea el contador diario si cambió el día UTC.
    
    Usa usage_reset_at (timestamptz) y compara solo la fecha UTC.
    """
    now_utc = datetime.now(timezone.utc)
    # Si es la primera vez (None) o cambió el día UTC, resetear
    if user.usage_reset_at is None or user.usage_reset_at.date() != now_utc.date():
        user.usage_reset_at = now_utc
        user.messages_sent_today = 0


def check_message_limits(user: User, conversation: Conversation) -> None:
    """Lanza 429 si el usuario alcanzo el limite diario de mensajes o la
    conversacion el de iteraciones. Se llama con el row lock ya tomado."""
    _reset_daily_counter_if_needed(user)

    limit = user.daily_message_limit
    if user.messages_sent_today >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Limite de {limit} mensajes diarios "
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