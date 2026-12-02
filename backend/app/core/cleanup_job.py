"""Job de limpieza periódica de usuarios soft-deleted huérfanos.

Ejecuta: borra usuarios donde:
- deleted_at < now() - 30 días
- is_registered = false (solo cuentas anónimas)
- sin conversaciones (y por tanto sin mensajes, por FK CASCADE)

Se puede ejecutar como:
- APScheduler job en main.py lifespan (recomendado para deploy simple)
- pg_cron en PostgreSQL (más robusto, no requiere app corriendo)
- Script standalone via cron/systemd
"""

from datetime import datetime, timedelta, timezone
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation
from app.models.user import User


async def cleanup_orphaned_anonymous_users(db: AsyncSession, days_old: int = 30) -> int:
    """Borra usuarios anónimos soft-deleted antiguos sin conversaciones.
    
    Args:
        db: Sesión de base de datos
        days_old: Antigüedad mínima en días para ser elegible (default 30)
    
    Returns:
        Número de usuarios borrados
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_old)
    
    # Borrar usuarios anónimos soft-deleted antiguos que no tienen conversaciones
    # La FK CASCADE en conversations->users y messages->conversations 
    # limpiará los datos asociados automáticamente.
    result = await db.execute(
        delete(User).where(
            User.deleted_at.is_not(None),
            User.deleted_at < cutoff,
            User.is_registered == False,  # solo anónimos
            ~User.id.in_(select(Conversation.user_id)),
        )
    )
    
    await db.commit()
    return result.rowcount