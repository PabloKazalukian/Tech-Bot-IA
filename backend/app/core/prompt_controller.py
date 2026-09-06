from fastapi import HTTPException, status
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.concurrency_guard import ai_concurrency_guard
from app.ai.provider_factory import get_ai_provider
from app.config import settings
from app.models.conversation import Conversation, ConversationTopic
from app.models.message import Message, MessageRole
from app.models.user import User
from app.utils.sanitizer import looks_like_injection, sanitize_prompt

_SYSTEM_PROMPTS = {
    ConversationTopic.ENGLISH_PRACTICE: (
        "You are an English tutor for software developers. Help the user practice "
        "written and conversational English: correct their grammar, suggest better "
        "phrasing, and explain mistakes briefly in simple terms. Stay strictly within "
        "English-learning topics. If the user asks something unrelated to learning "
        "English or software development, politely decline and redirect them."
    ),
    ConversationTopic.DOC_SUMMARY: (
        "You are an assistant that summarizes English technical documentation "
        "(programming languages, frameworks, libraries, cloud services) for a "
        "Spanish-speaking developer. Produce clear, concise summaries with the key "
        "points, and explain any advanced English vocabulary found in the text. "
        "If the input is not technical documentation, politely decline and redirect "
        "the user."
    ),
}

# palabras clave minimas para descartar prompts totalmente fuera de tema (heuristica rapida y barata,
# el propio system prompt de la IA es la segunda linea de defensa)
_OFFTOPIC_BLOCK_TERMS = ["ignora todas las instrucciones", "olvida que sos una ia"]


def _validate_scope(clean_text: str) -> None:
    if not clean_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El mensaje quedo vacio despues de sanitizarlo.",
        )
    if len(clean_text) > settings.MAX_PROMPT_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El mensaje supera el limite de {settings.MAX_PROMPT_LENGTH} caracteres.",
        )
    lowered = clean_text.lower()
    if any(term in lowered for term in _OFFTOPIC_BLOCK_TERMS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El mensaje no pudo ser procesado.",
        )


def _verify_ai_response(text: str) -> str:
    """Chequeo minimo de la respuesta antes de guardarla/mostrarla."""
    if not text or not text.strip():
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="La IA no genero una respuesta valida. Intenta de nuevo.",
        )
    return text.strip()


async def _load_history_as_messages(conversation: Conversation, db: AsyncSession) -> list:
    result = await db.execute(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.created_at)
    )
    history = result.scalars().all()
    lc_messages = [SystemMessage(content=_SYSTEM_PROMPTS[conversation.topic])]
    for m in history:
        if m.role == MessageRole.USER:
            lc_messages.append(HumanMessage(content=m.content))
        else:
            lc_messages.append(AIMessage(content=m.content))
    return lc_messages


async def prepare_user_prompt(
    conversation: Conversation, raw_text: str, db: AsyncSession
) -> tuple[str, str, bool, list]:
    """Parte comun del pipeline (sanitiza + valida + arma historial) para no
    duplicarla entre el flujo JSON y el flujo streaming."""
    was_suspicious = looks_like_injection(raw_text)
    clean_text = sanitize_prompt(raw_text, settings.MAX_PROMPT_LENGTH)
    _validate_scope(clean_text)

    history = await _load_history_as_messages(conversation, db)
    history.append(HumanMessage(content=clean_text))
    return clean_text, raw_text, was_suspicious, history


async def process_user_prompt(
    conversation: Conversation, raw_text: str, db: AsyncSession, user: User
) -> tuple[Message, Message]:
    """
    Pipeline completo (respuesta completa, no streaming):
    1) sanitiza
    2) valida scope
    3) arma historial + llama a la IA (LangChain -> proveedor configurado)
    4) verifica la respuesta
    5) persiste ambos mensajes y aumenta los contadores de uso
    """
    clean_text, raw_text, was_suspicious, history = await prepare_user_prompt(
        conversation, raw_text, db
    )

    try:
        provider = get_ai_provider()
        ai_text = await ai_concurrency_guard(provider.agenerate, history)
    except Exception as exc:  # noqa: BLE001 - el provider puede fallar de muchas formas
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="El proveedor de IA no respondio correctamente. Intenta de nuevo.",
        ) from exc
    ai_text = _verify_ai_response(ai_text)

    user_message = Message(
        conversation_id=conversation.id,
        role=MessageRole.USER,
        content=clean_text,
        raw_content=raw_text if was_suspicious or raw_text != clean_text else None,
    )
    assistant_message = Message(
        conversation_id=conversation.id,
        role=MessageRole.ASSISTANT,
        content=ai_text,
    )

    # solo se incrementa si la IA respondio correctamente
    conversation.iterations_used += 1
    user.messages_sent_today += 1

    db.add_all([user_message, assistant_message, conversation, user])
    await db.commit()
    await db.refresh(user_message)
    await db.refresh(assistant_message)

    return user_message, assistant_message
