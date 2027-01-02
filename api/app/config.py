import os
import secrets
from urllib.parse import urlsplit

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
        self.gemini_agent_model = os.getenv("GEMINI_AGENT_MODEL", "gemini-3.1-flash-lite")
        self.agent_database_url = os.getenv("AGENT_DATABASE_URL", "")
        self.agent_local_demo = os.getenv("AGENT_LOCAL_DEMO", "0") == "1"
        self.rate_agent = _positive_limit("RATE_AGENT_PER_MINUTE", 10)
        self.rate_agent_reads = _positive_limit("RATE_AGENT_READS_PER_MINUTE", 120)
        self.rate_offcuts = _positive_limit("RATE_OFFCUTS_PER_MINUTE", 5)
        self.nesting_time_limit_s = int(os.getenv("NESTING_TIME_LIMIT_S", "10"))
        # Kosong = pemasok tiruan di API ini sendiri.
        self.supplier_webhook_url = os.getenv("SUPPLIER_WEBHOOK_URL") or (
            f"http://127.0.0.1:{os.getenv('PORT', '8000')}/mock-supplier/orders")
        self.supplier_webhook_secret = os.getenv("SUPPLIER_WEBHOOK_SECRET") or secrets.token_hex(32)
        self.gemini_lite_model = os.getenv("GEMINI_LITE_MODEL", "gemini-3.1-flash-lite")
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.rate_parse = _positive_limit("RATE_PARSE_PER_MINUTE", 5)
        self.rate_me = _positive_limit("RATE_ME_PER_MINUTE", 60)
        self.rate_auth_failures = _positive_limit("RATE_AUTH_FAILURES_PER_MINUTE", 20)
        self.rate_suppliers = _positive_limit("RATE_SUPPLIERS_PER_MINUTE", 60)
        self.rate_profile_writes = _positive_limit("RATE_PROFILE_WRITES_PER_MINUTE", 20)
        self.database_url = os.getenv("DATABASE_URL", "")
        self.supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")

    def local_agent_enabled(self) -> bool:
        # Jalur langsung hanya untuk demo lokal. Produksi memakai outbox.
        if (not self.agent_local_demo or self.agent_database_url
                or os.getenv("CELERY_BROKER_URL") or os.getenv("CELERY_RESULT_BACKEND")):
            return False
        try:
            broker = urlsplit(self.redis_url)
            webhook = urlsplit(self.supplier_webhook_url)
            loopback = {"localhost", "127.0.0.1", "::1"}
            return (broker.scheme == "redis" and broker.hostname in loopback
                    and ";" not in self.redis_url and not broker.query and webhook.scheme == "http"
                    and webhook.hostname in loopback and webhook.path == "/mock-supplier/orders")
        except ValueError:
            return False


settings = Settings()
