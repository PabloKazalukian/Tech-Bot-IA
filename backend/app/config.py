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
    JWT_SECRET: str = Field(..., description="Secret key for JWT signing")
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = Field(..., description="JWT expiration in minutes")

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

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
