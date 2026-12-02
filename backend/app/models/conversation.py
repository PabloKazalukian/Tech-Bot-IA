import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ConversationTopic(str, enum.Enum):
    ENGLISH_PRACTICE = "english_practice"
    DOC_SUMMARY = "doc_summary"


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    title: Mapped[str] = mapped_column(String, default="Nueva conversacion")
    topic: Mapped[ConversationTopic] = mapped_column(
        Enum(ConversationTopic), default=ConversationTopic.ENGLISH_PRACTICE
    )

    # cantidad de pares prompt/respuesta ya usados (limite MAX_ITERATIONS_PER_CONVERSATION)
    iterations_used: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    user: Mapped["User"] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.created_at",
    )

    __table_args__ = (
        # Índice compuesto para query caliente: listar conversaciones del usuario ordenadas por recientes
        Index(
            "ix_conversations_user_created",
            "user_id",
            "created_at",
            postgresql_ops={"created_at": "DESC"},
        ),
    )

    @property
    def iterations_remaining(self) -> int:
        from app.config import settings

        return max(settings.MAX_ITERATIONS_PER_CONVERSATION - self.iterations_used, 0)
