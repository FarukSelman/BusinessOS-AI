from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):

    PROJECT_NAME: str
    PROJECT_VERSION: str

    DEBUG: bool

    API_V1_PREFIX: str

    POSTGRES_SERVER: str
    POSTGRES_PORT: int
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str

    SECRET_KEY: str
    ALGORITHM: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int

    OPENAI_API_KEY: str | None = None
    # Chat model of the AI assistant (router + agents). Change it in .env; the
    # thesis evaluation was measured with gpt-4o-mini.
    OPENAI_CHAT_MODEL: str = "gpt-4o-mini"
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    LLM_PROVIDER: str = "mock"

    # ==========================
    # Voice input (speech to text for the AI chat)
    # ==========================
    # Checked against the API (models.retrieve + a short real call) on 2026-11-25.
    OPENAI_TRANSCRIBE_MODEL: str = "gpt-transcribe"
    TRANSCRIBE_LANGUAGE: str = "tr"
    TRANSCRIBE_TIMEOUT_SECONDS: float = 30.0
    TRANSCRIBE_MAX_BYTES: int = 5 * 1024 * 1024   # 60 s of browser audio is well under 1 MB
    TRANSCRIBE_MAX_SECONDS: int = 60              # enforced by the recorder in the browser
    TRANSCRIBE_LIMIT: int = 20                    # recordings per user and business ...
    TRANSCRIBE_WINDOW_SECONDS: int = 600          # ... per 10 minutes

    # ==========================
    # Mail
    # ==========================

    MAIL_USERNAME: str = ""
    MAIL_PASSWORD: str = ""

    MAIL_FROM: str = ""
    MAIL_FROM_NAME: str = "BusinessOS AI"

    MAIL_SERVER: str = "sandbox.smtp.mailtrap.io"
    MAIL_PORT: int = 2525

    MAIL_USE_TLS: bool = True
    MAIL_USE_SSL: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore",   # Tanınmayan env değişkenlerini görmezden gel
    )

    EMBEDDING_PROVIDER: str = "mock"

    # ==========================
    # Time zone / background jobs
    # ==========================

    # Appointment dates and times are stored without a time zone and are
    # interpreted in this zone (reminder scheduling, "now" comparisons).
    APP_TIMEZONE: str = "Europe/Istanbul"

    CELERY_BROKER_URL: str = "redis://localhost:6379/0"

    # Appointment reminders
    REMINDER_SCAN_INTERVAL_SECONDS: int = 300
    REMINDER_MIN_LEAD_MINUTES: int = 60
    REMINDER_MAX_ATTEMPTS: int = 3
    MAIL_TIMEOUT_SECONDS: int = 10

    # ==========================
    # WhatsApp reminders (Meta WhatsApp Cloud API)
    # ==========================
    # Without both of these, WhatsApp reminders run in simulation mode: nothing
    # is sent, what would be sent is recorded and shown on the page.
    WHATSAPP_ACCESS_TOKEN: str = ""       # secret: .env only, never logged
    WHATSAPP_PHONE_NUMBER_ID: str = ""
    WHATSAPP_API_VERSION: str = "v23.0"
    # Approved template in Meta (category UTILITY). The language code is NOT
    # verified against Meta's list; check it in WhatsApp Manager.
    WHATSAPP_TEMPLATE_NAME: str = "randevu_hatirlatma"
    WHATSAPP_TEMPLATE_LANGUAGE: str = "tr"
    WHATSAPP_TIMEOUT_SECONDS: float = 15.0
    WHATSAPP_MAX_PER_SCAN: int = 50       # per business; the rest waits for the next scan
    REMINDER_TEST_LIMIT: int = 5          # test sends per user and business ...
    REMINDER_TEST_WINDOW_SECONDS: int = 600  # ... per 10 minutes

    CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    # ==========================
    # AI insights card (dashboard)
    # ==========================
    INSIGHTS_MODEL: str = "gpt-4o-mini"
    INSIGHTS_TIMEOUT_SECONDS: float = 20.0
    INSIGHTS_REFRESH_COOLDOWN_MINUTES: int = 60

    # ==========================
    # Public booking page protection
    # ==========================
    RATE_LIMIT_REDIS_URL: str = "redis://localhost:6379/1"
    PUBLIC_BOOKING_LIMIT: int = 5             # bookings per IP ...
    PUBLIC_BOOKING_WINDOW_SECONDS: int = 600  # ... per 10 minutes
    PUBLIC_QUERY_LIMIT: int = 60              # slot/info lookups per IP ...
    PUBLIC_QUERY_WINDOW_SECONDS: int = 60     # ... per minute
    PUBLIC_BOOKING_MAX_OPEN_PER_PHONE: int = 3  # upcoming PENDING bookings per phone and business

    # ==========================
    # Google sign-in (OAuth 2.0 authorization code flow)
    # ==========================
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    # Must match an "Authorized redirect URI" in Google Cloud Console.
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/v1/auth/google/callback"
    # Where the browser is sent after Google sign-in.
    FRONTEND_URL: str = "http://localhost:3000"

    # ==========================
    # Audit log (KVKK)
    # ==========================
    # Proposed defaults; the final periods are to be confirmed with legal counsel
    # ("hukukçu görüşüyle netleşecek"). Data changes / sign-in and 403 events.
    AUDIT_RETENTION_DAYS: int = 365
    AUDIT_SECURITY_RETENTION_DAYS: int = 180
    # Key for the HMAC of e-mails in failed sign-ins; derived from SECRET_KEY when empty.
    AUDIT_HMAC_KEY: str = ""


settings = Settings()
