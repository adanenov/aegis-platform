import asyncio
import json
import os
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from src.config import settings
from src.database import check_db_connection

PROMETHEUS_URL = (
    "http://monitoring-kube-prometheus-prometheus.monitoring.svc.cluster.local:9090"
)
ARGOCD_HEALTH_URL = "http://argocd-server.argocd.svc.cluster.local/healthz"
MINIO_HEALTH_URL = "http://aegis-minio:9000/minio/health/live"
SHOP_BASE_URL = "http://novastore-shop.shop.svc.cluster.local"

K8S_SA_TOKEN = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
K8S_SA_CA = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")


def _http_ok(url: str, timeout: float = 1.5) -> bool:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def _http_json(url: str, timeout: float = 2.0) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _k8s_get_json(path: str, timeout: float = 2.0) -> dict[str, Any] | None:
    if not K8S_SA_TOKEN.exists():
        return None
    host = os.getenv("KUBERNETES_SERVICE_HOST")
    port = os.getenv("KUBERNETES_SERVICE_PORT", "443")
    if not host:
        return None

    try:
        token = K8S_SA_TOKEN.read_text(encoding="utf-8").strip()
        ctx = ssl.create_default_context(
            cafile=str(K8S_SA_CA) if K8S_SA_CA.exists() else None
        )
        url = f"https://{host}:{port}{path}"
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _prom_query(expr: str, timeout: float = 1.5) -> float | None:
    qs = urllib.parse.urlencode({"query": expr})
    payload = _http_json(f"{PROMETHEUS_URL}/api/v1/query?{qs}", timeout=timeout)
    if not payload:
        return None
    result = payload.get("data", {}).get("result", [])
    if not result:
        return None
    try:
        val = float(result[0]["value"][1])
        return None if val != val else val
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def _collect_platform_status_sync() -> dict[str, Any]:
    db_ok = check_db_connection()
    prom_ok = _http_ok(f"{PROMETHEUS_URL}/-/healthy")
    argocd_ok = _http_ok(ARGOCD_HEALTH_URL)
    minio_ok = _http_ok(MINIO_HEALTH_URL)
    shop_ok = _http_ok(f"{SHOP_BASE_URL}/ready")

    target_ns = "shop" if shop_ok else "app"
    target_pod_regex = "novastore-shop-.*" if shop_ok else "aegis-app-.*"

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
            f'count(kube_pod_status_ready{{namespace="{target_ns}", '
            f'pod=~"{target_pod_regex}", condition="true"}} == 1)'
        )
        err_val = _prom_query(
            f'100 * (sum(rate(http_requests_total{{namespace="{target_ns}", status=~"5.."}}[1m])) '
            "or vector(0)) "
            f'/ clamp_min(sum(rate(http_requests_total{{namespace="{target_ns}"}}[1m])), 0.001)'
        )
        if err_val is not None:
            error_rate_pct = round(err_val, 2)

        lat_val = _prom_query(
            "histogram_quantile(0.95, "
            f'sum(rate(http_request_duration_seconds_bucket{{namespace="{target_ns}"}}[2m])) '
            "by (le))"
        )
        if lat_val is not None:
            p95_latency_ms = round(lat_val * 1000.0, 2)

        rps_val = _prom_query(
            f'sum(rate(http_requests_total{{namespace="{target_ns}"}}[1m]))'
        )
        if rps_val is not None:
            rps = round(rps_val, 2)

    return {
        "app": {
            "name": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "hostname": settings.HOSTNAME,
            "fault_rate": settings.FAULT_RATE,
        },
        "target_workload": {
            "name": "NovaStore E-Commerce" if shop_ok else "Aegis Platform",
            "namespace": target_ns,
        },
        "services": {
            "shop": "online" if shop_ok else "offline",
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


def _collect_sre_telemetry_sync() -> dict[str, Any]:
    # 1. Velero Backups & Schedules
    backups_raw = _k8s_get_json("/apis/velero.io/v1/namespaces/velero/backups") or {}
    backups = []
    for item in backups_raw.get("items", []):
        meta = item.get("metadata", {})
        st = item.get("status", {})
        backups.append(
            {
                "name": meta.get("name", ""),
                "phase": st.get("phase", "Unknown"),
                "created_at": meta.get("creationTimestamp", ""),
                "completed_at": st.get("completionTimestamp", ""),
                "errors": st.get("errors", 0),
                "warnings": st.get("warnings", 0),
            }
        )
    backups.sort(key=lambda b: b["created_at"], reverse=True)

    schedules_raw = _k8s_get_json("/apis/velero.io/v1/namespaces/velero/schedules") or {}
    schedules = [
        {
            "name": item.get("metadata", {}).get("name", ""),
            "schedule": item.get("spec", {}).get("schedule", ""),
            "last_backup": item.get("status", {}).get("lastBackup", ""),
            "phase": item.get("status", {}).get("phase", "Enabled"),
        }
        for item in schedules_raw.get("items", [])
    ]

    # 2. Argo Rollouts & AnalysisRuns (prefer managed shop workload, fallback to app)
    rollout_raw = _k8s_get_json(
        "/apis/argoproj.io/v1alpha1/namespaces/shop/rollouts/novastore-shop"
    )
    runs_ns = "shop"
    if not rollout_raw:
        rollout_raw = _k8s_get_json(
            "/apis/argoproj.io/v1alpha1/namespaces/app/rollouts/aegis-app"
        )
        runs_ns = "app"

    rollout_info = None
    if rollout_raw:
        st = rollout_raw.get("status", {})
        rollout_info = {
            "name": rollout_raw.get("metadata", {}).get("name", ""),
            "namespace": runs_ns,
            "phase": st.get("phase", "Unknown"),
            "replicas": st.get("replicas", 0),
            "ready_replicas": st.get("readyReplicas", 0),
            "updated_replicas": st.get("updatedReplicas", 0),
            "message": st.get("message", ""),
        }

    runs_raw = _k8s_get_json(f"/apis/argoproj.io/v1alpha1/namespaces/{runs_ns}/analysisruns") or {}
    analysis_runs = []
    for item in runs_raw.get("items", []):
        meta = item.get("metadata", {})
        st = item.get("status", {})
        analysis_runs.append(
            {
                "name": meta.get("name", ""),
                "phase": st.get("phase", "Unknown"),
                "created_at": meta.get("creationTimestamp", ""),
                "message": st.get("message", ""),
            }
        )
    analysis_runs.sort(key=lambda r: r["created_at"], reverse=True)

    # 3. Live Prometheus Alerts
    alerts_raw = _http_json(f"{PROMETHEUS_URL}/api/v1/alerts") or {}
    alerts = []
    for alert in alerts_raw.get("data", {}).get("alerts", []):
        labels = alert.get("labels", {})
        ann = alert.get("annotations", {})
        alertname = labels.get("alertname", "")
        if alertname == "Watchdog":
            continue
        alerts.append(
            {
                "name": alertname,
                "state": alert.get("state", "unknown"),
                "severity": labels.get("severity", "info"),
                "summary": ann.get("summary") or ann.get("description") or "",
                "active_at": alert.get("activeAt", ""),
            }
        )

    return {
        "in_cluster": K8S_SA_TOKEN.exists(),
        "rollout": rollout_info,
        "backups": backups[:10],
        "schedules": schedules,
        "analysis_runs": analysis_runs[:10],
        "alerts": alerts,
    }


def _probe_shop_traffic_sync(count: int = 10) -> dict[str, Any]:
    start = time.perf_counter()
    ok = 0
    for _ in range(count):
        if _http_ok(f"{SHOP_BASE_URL}/api/products", timeout=2.0):
            ok += 1
    elapsed_ms = round((time.perf_counter() - start) * 1000)
    return {"target": "NovaStore E-Commerce", "total": count, "ok": ok, "elapsed_ms": elapsed_ms}


async def collect_platform_status() -> dict[str, Any]:
    return await asyncio.to_thread(_collect_platform_status_sync)


async def collect_sre_telemetry() -> dict[str, Any]:
    return await asyncio.to_thread(_collect_sre_telemetry_sync)


async def probe_shop_traffic(count: int = 10) -> dict[str, Any]:
    return await asyncio.to_thread(_probe_shop_traffic_sync, count)
