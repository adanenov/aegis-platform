import asyncio
import json
import urllib.parse
import urllib.request
from typing import Any

from src.config import settings
from src.database import check_db_connection

PROMETHEUS_URL = (
    "http://monitoring-kube-prometheus-prometheus.monitoring.svc.cluster.local:9090"
)
ARGOCD_HEALTH_URL = "http://argocd-server.argocd.svc.cluster.local/healthz"
MINIO_HEALTH_URL = "http://aegis-minio:9000/minio/health/live"


def _http_ok(url: str, timeout: float = 1.5) -> bool:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def _prom_query(expr: str, timeout: float = 1.5) -> float | None:
    try:
        qs = urllib.parse.urlencode({"query": expr})
        url = f"{PROMETHEUS_URL}/api/v1/query?{qs}"
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        result = payload.get("data", {}).get("result", [])
        if not result:
            return None
        val = float(result[0]["value"][1])
        if val != val:  # NaN check
            return None
        return val
    except Exception:
        return None


def _collect_platform_status_sync() -> dict[str, Any]:
    db_ok = check_db_connection()
    prom_ok = _http_ok(f"{PROMETHEUS_URL}/-/healthy")
    argocd_ok = _http_ok(ARGOCD_HEALTH_URL)
    minio_ok = _http_ok(MINIO_HEALTH_URL)

    ready_nodes = None
    ready_replicas = None
    error_rate_pct = None
    p95_latency_ms = None
    rps = None

    if prom_ok:
        ready_nodes = _prom_query(
            'sum(kube_node_status_condition{condition="Ready", status="true"})'
        )
        ready_replicas = _prom_query(
            'count(kube_pod_status_ready{namespace="app", '
            'pod=~"aegis-app-.*", condition="true"} == 1)'
        )
        err_val = _prom_query(
            '100 * (sum(rate(http_requests_total{namespace="app", status=~"5.."}[1m])) '
            'or vector(0)) '
            '/ clamp_min(sum(rate(http_requests_total{namespace="app"}[1m])), 0.001)'
        )
        if err_val is not None:
            error_rate_pct = round(err_val, 2)

        lat_val = _prom_query(
            "histogram_quantile(0.95, "
            'sum(rate(http_request_duration_seconds_bucket{namespace="app"}[2m])) by (le))'
        )
        if lat_val is not None:
            p95_latency_ms = round(lat_val * 1000.0, 2)

        rps_val = _prom_query('sum(rate(http_requests_total{namespace="app"}[1m]))')
        if rps_val is not None:
            rps = round(rps_val, 2)

    return {
        "app": {
            "name": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "hostname": settings.HOSTNAME,
            "fault_rate": settings.FAULT_RATE,
        },
        "services": {
            "postgres": "online" if db_ok else "offline",
            "prometheus": "online" if prom_ok else "offline",
            "argocd": "online" if argocd_ok else "offline",
            "minio": "online" if minio_ok else "offline",
        },
        "metrics": {
            "ready_nodes": int(ready_nodes) if ready_nodes is not None else None,
            "ready_replicas": int(ready_replicas) if ready_replicas is not None else None,
            "error_rate_pct": error_rate_pct,
            "p95_latency_ms": p95_latency_ms,
            "rps": rps,
        },
    }


async def collect_platform_status() -> dict[str, Any]:
    return await asyncio.to_thread(_collect_platform_status_sync)
