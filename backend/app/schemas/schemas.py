import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.conversation import ConversationTopic
from app.models.message import MessageRole


# ---------- Auth ----------
class AnonymousSessionResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    anonymous_id: uuid.UUID


class GoogleCallbackResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    is_registered: bool


class UserOut(BaseModel):
    id: uuid.UUID
    email: str | None
    display_name: str | None
    is_registered: bool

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
    created_at: datetime

    class Config:
        from_attributes = True


# ---------- Message ----------
class MessageIn(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)


class MessageOut(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class ChatResponse(BaseModel):
    user_message: MessageOut
    assistant_message: MessageOut
    iterations_used: int
    iterations_remaining: int
