import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String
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
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)

    title: Mapped[str] = mapped_column(String, default="Nueva conversacion")
    topic: Mapped[ConversationTopic] = mapped_column(
        Enum(ConversationTopic), default=ConversationTopic.ENGLISH_PRACTICE
    )

    # cantidad de pares prompt/respuesta ya usados (limite MAX_ITERATIONS_PER_CONVERSATION)
    iterations_used: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )

    user: Mapped["User"] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.created_at",
    )

    @property
    def iterations_remaining(self) -> int:
        from app.config import settings

        return max(settings.MAX_ITERATIONS_PER_CONVERSATION - self.iterations_used, 0)
