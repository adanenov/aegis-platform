import os
import socket


class ShopSettings:
    APP_NAME: str = os.getenv("APP_NAME", "NovaStore E-Commerce")
    APP_VERSION: str = os.getenv("APP_VERSION", "1.0.0")
    HOSTNAME: str = os.getenv("HOSTNAME", socket.gethostname())
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://shop:shop@localhost:5432/shop",
    )
    FAULT_RATE: float = float(os.getenv("FAULT_RATE", "0.0"))
    FAULT_LATENCY_MS: int = int(os.getenv("FAULT_LATENCY_MS", "0"))


settings = ShopSettings()
