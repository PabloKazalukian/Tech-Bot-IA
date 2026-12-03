import asyncio
import hashlib

import bcrypt


def _digest(password: str) -> bytes:
    # bcrypt solo usa los primeros 72 bytes; pre-hash de un solo round con
    # SHA-256 para aceptar contraseñas mas largas sin truncar silenciosamente.
    return hashlib.sha256(password.encode("utf-8")).digest()


async def hash_password(password: str) -> str:
    """Versión async que delega a thread pool para no bloquear el event loop."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,  # default executor (ThreadPoolExecutor)
        lambda: bcrypt.hashpw(_digest(password), bcrypt.gensalt()).decode("utf-8")
    )


async def verify_password(plain: str, hashed: str) -> bool:
    """Versión async que delega a thread pool para no bloquear el event loop."""
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            lambda: bcrypt.checkpw(_digest(plain), hashed.encode("utf-8"))
        )
    except ValueError:
        return False