"""Modelo de uso de tokens por mensaje (para facturación, analytics, planes pagos)."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class MessageUsage(Base):
    """Registro de uso de tokens/costo por mensaje del asistente.
    
    Se crea automáticamente en cada respuesta de IA (flujo JSON y streaming).
    Permite: facturación, analytics, límites por plan, debugging.
    """
    __tablename__ = "message_usage"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )

    # Proveedor y modelo usado
    provider: Mapped[str] = mapped_column(String(50), nullable=False)  # "groq", "openai", "anthropic"
    model: Mapped[str] = mapped_column(String(100), nullable=False)    # "openai/gpt-oss-120b", "gpt-4o-mini", etc.

    # Tokens
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)

    # Costo en USD (6 decimales = micro-USD precision)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # Relaciones (opcionales, para navegación ORM)
    user: Mapped["User"] = relationship()
    conversation: Mapped["Conversation"] = relationship()
    message: Mapped["Message"] = relationship()

    # Índices para queries comunes
    __table_args__ = (
        Index("ix_message_usage_user_created", "user_id", "created_at"),
        Index("ix_message_usage_conversation_created", "conversation_id", "created_at"),
    )