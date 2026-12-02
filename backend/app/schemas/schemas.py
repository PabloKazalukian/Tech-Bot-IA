import uuid
from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

from app.models.conversation import ConversationTopic
from app.models.message import MessageRole

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
    has_more: bool


# ---------- Auth ----------
class AnonymousSessionResponse(BaseModel):
    # El access_token viaja en la cookie httpOnly (Fase 1), NO en el body.
    anonymous_id: uuid.UUID


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str | None = Field(None, min_length=1, max_length=100)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=1, max_length=128)


class UserOut(BaseModel):
    id: uuid.UUID
    anonymous_id: uuid.UUID
    email: str | None
    display_name: str | None
    is_registered: bool
    messages_sent_today: int
    messages_remaining_today: int
    daily_message_limit: int

    class Config:
        from_attributes = True


# ---------- Conversation ----------
class ConversationCreate(BaseModel):
    topic: ConversationTopic = ConversationTopic.ENGLISH_PRACTICE
    title: str | None = None


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    topic: ConversationTopic
    iterations_used: int
    iterations_remaining: int
    created_at: datetime

    class Config:
        from_attributes = True


class ConversationUpdate(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class ConversationListResponse(PaginatedResponse[ConversationOut]):
    pass


# ---------- Message ----------
# max_length alineado con MAX_PROMPT_LENGTH (2000) del settings
class MessageIn(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)


class MessageOut(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class MessageListResponse(PaginatedResponse[MessageOut]):
    pass


class ChatResponse(BaseModel):
    user_message: MessageOut
    assistant_message: MessageOut
    iterations_used: int
    iterations_remaining: int
