import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # ID anonimo generado en la primera conexion (siempre existe, incluso logeado)
    anonymous_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), unique=True, nullable=False, default=uuid.uuid4
    )

    email: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    google_id: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    display_name: Mapped[str | None] = mapped_column(String, nullable=True)

    is_registered: Mapped[bool] = mapped_column(Boolean, default=False)

    # id de la cookie de dispositivo persistente (Fase 1). Reemplaza al ip_hash
    # como clave de reconocimiento de la identidad anonima.
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), index=True, nullable=True
    )

    # hash SHA-256 de la IP + salt (senal secundaria de abuso; ya NO determina
    # que cuenta se devuelve. Se conserva solo con fines de deteccion de abuso).
    ip_hash: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)

    # --- control de uso diario ---
    messages_sent_today: Mapped[int] = mapped_column(Integer, default=0)
    usage_reset_date: Mapped[date] = mapped_column(Date, default=date.today)

    # --- guardrails de IA (Fase 3) ---
    # Cantidad de veces que el guardrail bloqueo un mensaje de este usuario.
    # No se banea automaticamente: queda disponible para revision manual.
    flagged_count: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )

    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def messages_remaining_today(self) -> int:
        from app.config import settings

        limit = self.daily_message_limit
        # reset diario espejo del rate limiter: se muestra el maximo si cambio de dia
        if self.usage_reset_date != date.today():
            return limit
        return max(limit - self.messages_sent_today, 0)

    @property
    def daily_message_limit(self) -> int:
        """Limite diario segun rol: los anonimos (TRIAL) tienen un limite bajo,
        los REGISTERED uno generoso (decision de diseno de Fase 1 del plan)."""
        from app.config import settings

        if self.is_registered:
            return settings.MAX_MESSAGES_PER_DAY
        return settings.MAX_MESSAGES_PER_DAY_TRIAL