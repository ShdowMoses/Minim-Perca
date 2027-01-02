import os

from dotenv import load_dotenv

load_dotenv()  # baca api/.env saat lokal; di Railway variabel sudah ada di environment


class Settings:
    """Konfigurasi dari environment variable."""

    def __init__(self) -> None:
        origins = os.getenv("CORS_ORIGINS", "http://localhost:3000")
        self.cors_origins = [o.strip() for o in origins.split(",") if o.strip()]
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "")
        self.gemini_lite_model = os.getenv("GEMINI_LITE_MODEL", "gemini-3.1-flash-lite")
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.database_url = os.getenv("DATABASE_URL", "")
        self.supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")


settings = Settings()
