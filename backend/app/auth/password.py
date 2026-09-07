import hashlib

import bcrypt


def _digest(password: str) -> bytes:
    # bcrypt solo usa los primeros 72 bytes; pre-hash de un solo round con
    # SHA-256 para aceptar contraseñas mas largas sin truncar silenciosamente.
    return hashlib.sha256(password.encode("utf-8")).digest()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_digest(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_digest(plain), hashed.encode("utf-8"))
    except ValueError:
        return False