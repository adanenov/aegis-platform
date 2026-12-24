import os
import socket


class Settings:
    APP_NAME: str = os.getenv("APP_NAME", "Aegis Platform Demo")
    APP_VERSION: str = os.getenv("APP_VERSION", "1.0.0")
    HOSTNAME: str = os.getenv("HOSTNAME", socket.gethostname())
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://aegis:aegis@localhost:5432/aegis",
    )
    FAULT_RATE: float = float(os.getenv("FAULT_RATE", "0.0"))
    FAULT_LATENCY_MS: int = int(os.getenv("FAULT_LATENCY_MS", "0"))
    # Without these values the portal stays read-only
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "")
    SESSION_KEY: str = os.getenv("SESSION_KEY", "")
    WEBHOOK_TOKEN: str = os.getenv("WEBHOOK_TOKEN", "")


settings = Settings()
