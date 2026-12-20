import asyncio
import random
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from src.config import settings
from src.database import check_db_connection, get_db, init_db
from src.metrics import ORDERS_CREATED_TOTAL, PrometheusMiddleware, metrics_response
from src.models import Order

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

CATALOG = [
    {
        "sku": "NB-PRO-14",
        "name": "NovaBook Pro 14 M-Series",
        "category": "Ноутбуки",
        "price_kzt": 689000,
        "badge": "Хит продаж",
        "specs": "16 ГБ RAM · 512 ГБ SSD · OLED 120Hz",
    },
    {
        "sku": "PH-ULTRA-26",
        "name": "NovaPhone 16 Ultra 256GB",
        "category": "Смартфоны",
        "price_kzt": 549000,
        "badge": "Новинка",
        "specs": "AMOLED 6.8\" · 5G · Титановый корпус",
    },
    {
        "sku": "HD-ANC-PRO",
        "name": "SoundWave ANC Studio",
        "category": "Аудио",
        "price_kzt": 145000,
        "badge": "В наличии",
        "specs": "Активное шумоподавление · 40ч работы",
    },
    {
        "sku": "MON-4K-27",
        "name": "VisionSharp 27\" 4K USB-C",
        "category": "Мониторы",
        "price_kzt": 239000,
        "badge": "Для DevOps",
        "specs": "IPS 4K UHD · Power Delivery 90W",
    },
    {
        "sku": "KB-MECH-75",
        "name": "KeyCraft 75% Mechanical",
        "category": "Периферия",
        "price_kzt": 64900,
        "badge": "В наличии",
        "specs": "Hot-Swap · Bluetooth / USB-C · PBT",
    },
    {
        "sku": "SSD-NVME-2T",
        "name": "HyperDrive NVMe Gen4 2TB",
        "category": "Накопители",
        "price_kzt": 98000,
        "badge": "Скидка",
        "specs": "7400 МБ/с чтение · PCIe 4.0 x4",
    },
]
CATALOG_BY_SKU = {p["sku"]: p for p in CATALOG}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)
app.add_middleware(PrometheusMiddleware)


class OrderCreate(BaseModel):
    customer_name: str = Field(..., min_length=2, max_length=120)
    product_sku: str = Field(..., min_length=2, max_length=64)
    quantity: int = Field(default=1, ge=1, le=20)


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_name: str
    product_sku: str
    product_name: str
    quantity: int
    total_kzt: int
    status: str
    created_at: datetime


async def maybe_inject_fault() -> None:
    if settings.FAULT_LATENCY_MS > 0:
        await asyncio.sleep(settings.FAULT_LATENCY_MS / 1000.0)
    if settings.FAULT_RATE > 0.0 and random.random() < settings.FAULT_RATE:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Simulated payment/order processing outage (Canary rollback test)",
        )


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "hostname": settings.HOSTNAME,
        "fault_rate": settings.FAULT_RATE,
    }


@app.get("/ready")
def ready():
    if not check_db_connection():
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "database": "unreachable"},
        )
    return {"status": "ready", "database": "connected"}


@app.get("/metrics", include_in_schema=False)
def metrics():
    return metrics_response()


@app.get("/api/products")
async def list_products():
    await maybe_inject_fault()
    return CATALOG


@app.get("/api/orders", response_model=list[OrderOut])
async def list_orders(db: Session = Depends(get_db)):
    await maybe_inject_fault()
    return db.query(Order).order_by(Order.id.desc()).limit(50).all()


@app.post("/api/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def create_order(payload: OrderCreate, db: Session = Depends(get_db)):
    await maybe_inject_fault()
    product = CATALOG_BY_SKU.get(payload.product_sku)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    order = Order(
        customer_name=payload.customer_name.strip(),
        product_sku=product["sku"],
        product_name=product["name"],
        quantity=payload.quantity,
        total_kzt=product["price_kzt"] * payload.quantity,
        status="paid",
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    ORDERS_CREATED_TOTAL.inc()
    return order


@app.delete("/api/orders/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_order(order_id: int, db: Session = Depends(get_db)):
    await maybe_inject_fault()
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    db.delete(order)
    db.commit()
