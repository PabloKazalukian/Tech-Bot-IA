import uuid
import sqlalchemy as sa
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Index, Integer, String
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
    # Momento exacto (UTC) del último reset del contador diario.
    # Reemplaza a usage_reset_date (DATE) para evitar dependencia de TZ del servidor.
    usage_reset_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # --- guardrails de IA (Fase 3) ---
    # Cantidad de veces que el guardrail bloqueo un mensaje de este usuario.
    # No se banea automaticamente: queda disponible para revision manual.
    flagged_count: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    # Soft delete: cuando no es NULL, el usuario está "borrado" lógicamente
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    # Índices parciales para queries sobre usuarios activos (no borrados)
    __table_args__ = (
        Index(
            "ix_users_active",
            "anonymous_id",
            postgresql_where=sa.text("deleted_at IS NULL"),
        ),
        Index(
            "ix_users_device_id_active",
            "device_id",
            postgresql_where=sa.text("deleted_at IS NULL"),
        ),
    )

    @property
    def messages_remaining_today(self) -> int:
        from app.config import settings

        limit = self.daily_message_limit
        # reset diario: comparamos solo la fecha (UTC) del último reset
        if self.usage_reset_at is None or self.usage_reset_at.date() != datetime.now(timezone.utc).date():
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