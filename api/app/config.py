import os


class Settings:
    """Konfigurasi dari environment variable."""

    def __init__(self) -> None:
        origins = os.getenv("CORS_ORIGINS", "http://localhost:3000")
        self.cors_origins = [o.strip() for o in origins.split(",") if o.strip()]


settings = Settings()
