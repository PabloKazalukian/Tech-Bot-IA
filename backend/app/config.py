from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv
import os

load_dotenv()

class Settings(BaseSettings):
    # --- App ---
    APP_NAME: str = os.getenv("APP_NAME", "Tech Bot IA")
    # "development" en local/LAN (http); cualquier otro valor (o default) => "production".
    ENV: str = os.getenv("ENV", "production")

    @property
    def is_dev(self) -> bool:
        return self.ENV == "development"

    @property
    def cookie_secure_default(self) -> bool:
        """Dev corre sobre http (localhost/LAN): cookies sin Secure.
        Prod corre sobre https: cookies con Secure."""
        return not self.is_dev

    # --- Database (Postgres en la nube, ej: Supabase / Neon / RDS) ---
    DATABASE_URL: str = os.getenv("DATABASE_URL")

    # --- JWT ---
    JWT_SECRET: str = os.getenv("JWT_SECRET")
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
    JWT_EXPIRE_MINUTES: int = os.getenv("JWT_EXPIRE_MINUTES")

    # --- Google OAuth ---
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID")
    GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET")
    GOOGLE_REDIRECT_URI: str = os.getenv("GOOGLE_REDIRECT_URI")
    # URL del frontend a la que se redirige tras el login con Google
    FRONTEND_URL: str = os.getenv("FRONTEND_URL")

    # --- CORS ---
    CORS_ORIGINS: str = os.getenv("CORS_ORIGINS", "http://localhost:3000")

    # --- IA / LangChain ---
    AI_PROVIDER: str = os.getenv("AI_PROVIDER")  # multi-provider: groq | openai | anthropic (a futuro)
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

    # --- Rate limiting ---
    MAX_MESSAGES_PER_DAY: int = os.getenv("MAX_MESSAGES_PER_DAY")  # cuenta REGISTERED
    MAX_MESSAGES_PER_DAY_TRIAL: int = os.getenv("MAX_MESSAGES_PER_DAY_TRIAL")  # cuenta anonima (Fase 1)
    MAX_ITERATIONS_PER_CONVERSATION: int = os.getenv("MAX_ITERATIONS_PER_CONVERSATION")  # pares prompt/respuesta por conversacion

    # --- Identidad anonima (hash de IP) ---
    IP_HASH_SALT: str = os.getenv("IP_HASH_SALT")

    # --- Prompt controller ---
    MAX_PROMPT_LENGTH: int = 2000

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
