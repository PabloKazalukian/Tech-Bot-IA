from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # --- App ---
    APP_NAME: str = "EnglishDevBot"
    ENV: str = "development"

    # --- Database (Postgres en la nube, ej: Supabase / Neon / RDS) ---
    DATABASE_URL: str = "postgresql+asyncpg://user:password@host:5432/dbname"

    # --- JWT ---
    JWT_SECRET: str = "change-me"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 dias

    # --- Google OAuth ---
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/auth/google/callback"

    # --- IA / LangChain ---
    AI_PROVIDER: str = "groq"  # multi-provider: groq | openai | anthropic (a futuro)
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"

    # --- Rate limiting ---
    MAX_CONVERSATIONS_PER_DAY: int = 4
    MAX_ITERATIONS_PER_CONVERSATION: int = 2  # pares prompt/respuesta por conversacion

    # --- Prompt controller ---
    MAX_PROMPT_LENGTH: int = 2000

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
