import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class RefreshToken(Base):
    """Refresh tokens revocables para rotación y logout real.

    Cada login genera un access token (15 min) + refresh token (7 días).
    El refresh token se almacena aquí y se rota en cada uso.
    El logout revoca el refresh token.
    """
    __tablename__ = "refresh_tokens"

    # JTI (JWT ID) como primary key - identificador único del token
    jti: Mapped[str] = mapped_column(String(36), primary_key=True)

    # Usuario al que pertenece el token
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Metadatos
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Revocación: NULL = activo, timestamp = revocado
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None, index=True
    )

    # Info del cliente para auditoría
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Relación opcional para navegación
    user: Mapped["User"] = relationship(back_populates="refresh_tokens")

    __table_args__ = (
        # Índice para limpieza eficiente de tokens expirados
        Index("ix_refresh_tokens_expires_at", "expires_at"),
        # Índice parcial para tokens activos (no revocados)
        Index(
            "ix_refresh_tokens_active",
            "user_id",
            "jti",
            postgresql_where=sa.text("revoked_at IS NULL"),
        ),
    )

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None

    @property
    def is_expired(self) -> bool:
        return datetime.now(timezone.utc) >= self.expires_at

    @property
    def is_valid(self) -> bool:
        return not self.is_revoked and not self.is_expired