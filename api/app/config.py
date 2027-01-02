import os
import secrets

from dotenv import load_dotenv

load_dotenv()  # baca api/.env saat lokal; di Railway variabel sudah ada di environment


class Settings:
    """Konfigurasi dari environment variable."""

    def __init__(self) -> None:
        origins = os.getenv("CORS_ORIGINS", "http://localhost:3000")
        self.cors_origins = [o.strip() for o in origins.split(",") if o.strip()]
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "")
        self.gemini_agent_model = os.getenv("GEMINI_AGENT_MODEL", "gemini-3.1-flash-lite")
        self.agent_database_url = os.getenv("AGENT_DATABASE_URL", "")  # kosong = SQLite lokal
        self.nesting_time_limit_s = int(os.getenv("NESTING_TIME_LIMIT_S", "10"))
        # Kosong = pemasok tiruan di API ini sendiri.
        self.supplier_webhook_url = os.getenv("SUPPLIER_WEBHOOK_URL") or (
            f"http://127.0.0.1:{os.getenv('PORT', '8000')}/mock-supplier/orders")
        self.supplier_webhook_secret = os.getenv("SUPPLIER_WEBHOOK_SECRET") or secrets.token_hex(32)
        self.gemini_lite_model = os.getenv("GEMINI_LITE_MODEL", "gemini-3.1-flash-lite")
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")


settings = Settings()
