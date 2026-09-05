import hashlib

from app.config import settings


def hash_ip(client_ip: str) -> str:
    """SHA-256 de la IP + salt. Nunca se guarda la IP cruda en la base."""
    return hashlib.sha256(f"{client_ip}:{settings.IP_HASH_SALT}".encode()).hexdigest()