import os

from dotenv import load_dotenv

load_dotenv()  # baca api/.env saat lokal; di Railway variabel sudah ada di environment


def _positive_limit(name: str, default: int) -> int:
    value = os.getenv(name, str(default))
    if not value.isascii() or not value.isdigit() or len(value) > 9 or int(value) < 1:
        raise ValueError(f"{name} harus berupa bilangan bulat positif")
    return int(value)


class Settings:
    """Konfigurasi dari environment variable."""

    def __init__(self) -> None:
        origins = os.getenv("CORS_ORIGINS", "http://localhost:3000")
        self.cors_origins = [o.strip() for o in origins.split(",") if o.strip()]
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "")
        self.gemini_lite_model = os.getenv("GEMINI_LITE_MODEL", "gemini-3.1-flash-lite")
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.rate_parse = _positive_limit("RATE_PARSE_PER_MINUTE", 5)
        self.rate_me = _positive_limit("RATE_ME_PER_MINUTE", 60)
        self.rate_auth_failures = _positive_limit("RATE_AUTH_FAILURES_PER_MINUTE", 20)
        self.rate_suppliers = _positive_limit("RATE_SUPPLIERS_PER_MINUTE", 60)
        self.rate_profile_writes = _positive_limit("RATE_PROFILE_WRITES_PER_MINUTE", 20)
        self.rate_order_reads = _positive_limit("RATE_ORDER_READS_PER_MINUTE", 120)
        self.rate_order_writes = _positive_limit("RATE_ORDER_WRITES_PER_MINUTE", 30)
        self.database_url = os.getenv("DATABASE_URL", "")
        self.supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")


settings = Settings()
