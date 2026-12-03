from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from dotenv import load_dotenv

load_dotenv()


class Settings(BaseSettings):
    # --- App ---
    APP_NAME: str = "Tech Bot IA"
    # "development" en local/LAN (http); cualquier otro valor => "production".
    ENV: str = "production"

    @property
    def is_dev(self) -> bool:
        return self.ENV == "development"

    @property
    def cookie_secure_default(self) -> bool:
        """Dev corre sobre http (localhost/LAN): cookies sin Secure.
        Prod corre sobre https: cookies con Secure."""
        return not self.is_dev

    # --- Database (Postgres en la nube, ej: Supabase / Neon / RDS) ---
    DATABASE_URL: str = Field(..., description="Postgres connection string")

    # --- JWT ---
    JWT_SECRET: str = Field(..., description="Secret key for JWT access tokens")
    JWT_REFRESH_SECRET: str = Field(..., description="Secret key for JWT refresh tokens")
    SESSION_SECRET: str = Field(..., description="Secret key for SessionMiddleware (OAuth)")
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_EXPIRE_MINUTES: int = Field(default=15, description="Access token expiration in minutes")
    JWT_REFRESH_EXPIRE_DAYS: int = Field(default=7, description="Refresh token expiration in days")

    # --- Google OAuth ---
    GOOGLE_CLIENT_ID: str = Field(default="", description="Google OAuth client ID")
    GOOGLE_CLIENT_SECRET: str = Field(default="", description="Google OAuth client secret")
    GOOGLE_REDIRECT_URI: str = Field(default="", description="Google OAuth redirect URI")
    # URL del frontend a la que se redirige tras el login con Google
    FRONTEND_URL: str = Field(default="http://localhost:3000", description="Frontend URL for redirects")

    # --- CORS ---
    CORS_ORIGINS: str = "http://localhost:3000"

    # --- IA / LangChain ---
    AI_PROVIDER: str = Field(default="groq", description="AI provider: groq | openai | anthropic")
    GROQ_API_KEY: str = Field(default="", description="Groq API key")
    GROQ_MODEL: str = "openai/gpt-oss-120b"

    # --- Rate limiting ---
    MAX_MESSAGES_PER_DAY: int = Field(..., description="Daily message limit for registered users")
    MAX_MESSAGES_PER_DAY_TRIAL: int = Field(..., description="Daily message limit for anonymous users")
    MAX_ITERATIONS_PER_CONVERSATION: int = Field(..., description="Max prompt/response pairs per conversation")

    # --- Identidad anonima (hash de IP) ---
    IP_HASH_SALT: str = Field(..., description="Salt for IP hashing")

    # --- Prompt controller ---
    MAX_PROMPT_LENGTH: int = 2000

    # --- IA / LLM limits ---
    GROQ_MAX_TOKENS: int = Field(default=4096, description="Max tokens per Groq response")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # Validaciones solo en producción
        if not self.is_dev:
            self._validate_production_settings()

    def _validate_production_settings(self) -> None:
        """Valida que en producción no se usen valores por defecto inseguros."""
        errors = []

        # Secrets no deben ser los valores por defecto
        if self.JWT_SECRET == "cambia-esto-por-un-secreto-largo-y-random":
            errors.append("JWT_SECRET debe cambiarse en producción (no usar valor por defecto)")

        if self.JWT_REFRESH_SECRET == "cambia-esto-por-un-secreto-largo-y-random":
            errors.append("JWT_REFRESH_SECRET debe cambiarse en producción (no usar valor por defecto)")

        if self.SESSION_SECRET == "cambia-esto-por-un-secreto-largo-y-random":
            errors.append("SESSION_SECRET debe cambiarse en producción (no usar valor por defecto)")

        if self.IP_HASH_SALT == "cambia-esto-por-un-salt-random":
            errors.append("IP_HASH_SALT debe cambiarse en producción (no usar valor por defecto)")

        # CORS no debe contener localhost en producción
        cors_origins = [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]
        for origin in cors_origins:
            if "localhost" in origin or "127.0.0.1" in origin:
                errors.append(f"CORS_ORIGINS no debe contener localhost en producción: {origin}")

        # FRONTEND_URL debe ser https en producción
        if self.FRONTEND_URL and not self.FRONTEND_URL.startswith("https://"):
            errors.append("FRONTEND_URL debe usar https:// en producción")

        # GOOGLE_REDIRECT_URI debe ser https en producción si está configurado
        if self.GOOGLE_REDIRECT_URI and not self.GOOGLE_REDIRECT_URI.startswith("https://"):
            errors.append("GOOGLE_REDIRECT_URI debe usar https:// en producción")

        if errors:
            raise ValueError("Configuración de producción inválida:\n" + "\n".join(f"  - {e}" for e in errors))


settings = Settings()
