import re

import bleach

# patrones tipicos de intento de prompt injection / jailbreak.
# PRIMERA linea barata de defensa: es EVADIBLE (roleplay, otro idioma,
# parafraseo); el chequeo real es el guardrail por modelo (app.ai.guardrail).
_INJECTION_PATTERNS = [
    r"ignore (all )?(previous|above) instructions",
    r"ignora (las )?instrucciones (anteriores|previas)",
    r"you are now",
    r"actua como si no tuvieras (reglas|restricciones)",
    r"system prompt",
    r"</?(system|assistant)>",
]

_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)


def sanitize_prompt(raw_text: str, max_length: int) -> str:
    """
    1) Recorta longitud
    2) Elimina HTML/scripts
    3) Neutraliza intentos de prompt injection (los marca, no los ejecuta)
    """
    text = raw_text.strip()[:max_length]
    text = bleach.clean(text, tags=[], attributes={}, strip=True)
    text = _INJECTION_RE.sub("[contenido filtrado]", text)
    return text


def looks_like_injection(raw_text: str) -> bool:
    return bool(_INJECTION_RE.search(raw_text))
