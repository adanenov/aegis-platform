import asyncio
import random
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from src.auth import require_admin, require_webhook
from src.auth import router as auth_router
from src.config import settings
from src.database import check_db_connection, get_db, init_db
from src.demo_status import collect_demo_status
from src.metrics import AUTO_INCIDENTS_TOTAL, PrometheusMiddleware, metrics_response
from src.models import IncidentItem
from src.platform_status import (
    collect_platform_status,
    collect_sre_telemetry,
    probe_shop_traffic,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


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
app.include_router(auth_router)


class IncidentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    severity: Literal["info", "warning", "critical"] = "info"


class IncidentUpdate(BaseModel):
    status: Literal["open", "resolved"]


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    severity: str
    status: str
    created_at: datetime


class AlertmanagerAlert(BaseModel):
    status: str = "firing"
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)


class AlertmanagerWebhook(BaseModel):
    status: str = "firing"
    alerts: list[AlertmanagerAlert] = Field(default_factory=list)


IGNORED_ALERTS = {"Watchdog", "InfoInhibitor"}


async def maybe_inject_fault() -> None:
    if settings.FAULT_LATENCY_MS > 0:
        await asyncio.sleep(settings.FAULT_LATENCY_MS / 1000.0)
    if settings.FAULT_RATE > 0.0 and random.random() < settings.FAULT_RATE:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Injected fault for resilience / canary rollback testing",
        )


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "app": settings.APP_NAME,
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


@app.get("/api/platform/status")
async def platform_status():
    return await collect_platform_status()


@app.get("/api/platform/sre")
async def platform_sre():
    return await collect_sre_telemetry()


@app.get("/api/platform/demo")
async def platform_demo():
    return await collect_demo_status()


@app.post("/api/platform/test-shop", dependencies=[Depends(require_admin)])
async def test_shop_traffic():
    return await probe_shop_traffic(10)


@app.get("/api/items", response_model=list[IncidentOut])
async def list_items(db: Session = Depends(get_db)):
    await maybe_inject_fault()
    return db.query(IncidentItem).order_by(IncidentItem.id.desc()).all()


@app.post(
    "/api/items",
    response_model=IncidentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
async def create_item(payload: IncidentCreate, db: Session = Depends(get_db)):
    await maybe_inject_fault()
    item = IncidentItem(title=payload.title, severity=payload.severity)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@app.patch(
    "/api/items/{item_id}",
    response_model=IncidentOut,
    dependencies=[Depends(require_admin)],
)
async def update_item(
    item_id: int,
    payload: IncidentUpdate,
    db: Session = Depends(get_db),
):
    await maybe_inject_fault()
    item = db.get(IncidentItem, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
    item.status = payload.status
    db.commit()
    db.refresh(item)
    return item


@app.delete(
    "/api/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
)
async def delete_item(item_id: int, db: Session = Depends(get_db)):
    await maybe_inject_fault()
    item = db.get(IncidentItem, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
    db.delete(item)
    db.commit()


@app.post("/api/alerts/webhook", dependencies=[Depends(require_webhook)])
def alertmanager_webhook(payload: AlertmanagerWebhook, db: Session = Depends(get_db)):
    created = 0
    resolved = 0
    ignored = 0

    for alert in payload.alerts:
        alertname = alert.labels.get("alertname", "").strip()
        if not alertname or alertname in IGNORED_ALERTS:
            ignored += 1
            continue

        prefix = f"[AUTO] {alertname}:"
        summary = (
            alert.annotations.get("summary")
            or alert.annotations.get("description")
            or "Automated alert from Prometheus Alertmanager"
        )
        raw_sev = alert.labels.get("severity", "warning").lower()
        severity = raw_sev if raw_sev in {"info", "warning", "critical"} else "warning"

        existing_open = (
            db.query(IncidentItem)
            .filter(IncidentItem.status == "open", IncidentItem.title.like(f"{prefix}%"))
            .all()
        )

        if alert.status == "firing":
            if not existing_open:
                title = f"{prefix} {summary}"[:200]
                db.add(IncidentItem(title=title, severity=severity, status="open"))
                AUTO_INCIDENTS_TOTAL.labels(action="created").inc()
                created += 1
        elif alert.status == "resolved":
            for item in existing_open:
                item.status = "resolved"
                AUTO_INCIDENTS_TOTAL.labels(action="resolved").inc()
                resolved += 1

    db.commit()
    return {"created": created, "resolved": resolved, "ignored": ignored}
