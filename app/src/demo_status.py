"""Read-only live view of the NovaStore canary release and disaster recovery for the demo tab."""

import asyncio
import json
import math
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from src.platform_status import (
    PROMETHEUS_URL,
    SHOP_BASE_URL,
    _http_json,
    _http_ok,
    _k8s_get_json,
)

NAMESPACE = "shop"
ROLLOUT = "novastore-shop"
ERROR_METRIC = "error-rate-5xx"
ORDERS_PAGE_LIMIT = 50  # /api/orders returns at most this many rows

ROLLOUTS_API = f"/apis/argoproj.io/v1alpha1/namespaces/{NAMESPACE}"
VELERO_API = "/apis/velero.io/v1/namespaces/velero"
TRAFFIC_QUERY = (
    "sum by (pod, status) (rate(http_requests_total{"
    f'namespace="{NAMESPACE}", pod=~"{ROLLOUT}-.*", path!~"/health|/ready"'
    "}[1m]))"
)


def _prom_vector(expr: str) -> list[dict[str, Any]]:
    qs = urllib.parse.urlencode({"query": expr})
    payload = _http_json(f"{PROMETHEUS_URL}/api/v1/query?{qs}") or {}
    return payload.get("data", {}).get("result", [])


def _parse_value(raw: str | None) -> float | None:
    """Argo stores a Prometheus vector as '[0.74]', or '[]' when there was no data."""
    try:
        value = json.loads(raw or "")
        value = float(value[0] if isinstance(value, list) else value)
    except (ValueError, TypeError, IndexError):
        return None
    return value if math.isfinite(value) else None


def _pod_ready(pod: dict[str, Any]) -> bool:
    conditions = pod.get("status", {}).get("conditions", [])
    return any(c.get("type") == "Ready" and c.get("status") == "True" for c in conditions)


def _build_version(
    pod_hash: str, pods: list[dict[str, Any]], traffic: list[dict[str, Any]]
) -> dict[str, Any]:
    own = [
        p
        for p in pods
        if p.get("metadata", {}).get("labels", {}).get("rollouts-pod-template-hash") == pod_hash
        and not p["metadata"].get("deletionTimestamp")
    ]
    env: dict[str, str] = {}
    if own:
        for item in own[0].get("spec", {}).get("containers", [{}])[0].get("env", []):
            env[item.get("name", "")] = item.get("value", "")

    total = errors = 0.0
    for row in traffic:
        if not row.get("metric", {}).get("pod", "").startswith(f"{ROLLOUT}-{pod_hash}-"):
            continue
        rate = float(row["value"][1])
        total += rate
        if row["metric"].get("status", "").startswith("5"):
            errors += rate

    return {
        "hash": pod_hash,
        "version": env.get("APP_VERSION"),
        "fault_rate": env.get("FAULT_RATE"),
        "pods": len(own),
        "ready": sum(_pod_ready(p) for p in own),
        "rps": round(total, 2),
        "error_rate_pct": round(100 * errors / total, 1) if total > 0 else None,
    }


def _build_analysis(runs: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not runs:
        return None
    run = max(runs, key=lambda r: r["metadata"].get("creationTimestamp", ""))
    st = run.get("status", {})
    measurements = [
        {
            "phase": m.get("phase", ""),
            "value": _parse_value(m.get("value")),
            "at": m.get("finishedAt", ""),
        }
        for metric in st.get("metricResults", [])
        if metric.get("name") == ERROR_METRIC
        for m in metric.get("measurements", [])
    ]
    return {
        "name": run["metadata"].get("name", ""),
        "hash": run["metadata"].get("labels", {}).get("rollouts-pod-template-hash"),
        "phase": st.get("phase", "Pending"),
        "message": st.get("message", ""),
        "started_at": run["metadata"].get("creationTimestamp", ""),
        "completed_at": st.get("completedAt", ""),
        "measurements": measurements,
    }


def _latest_for_shop(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    own = [
        i
        for i in (raw or {}).get("items", [])
        if NAMESPACE in (i.get("spec", {}).get("includedNamespaces") or [])
    ]
    return max(own, key=lambda i: i["metadata"].get("creationTimestamp", ""), default=None)


def _build_operation(item: dict[str, Any] | None) -> dict[str, Any] | None:
    if item is None:
        return None
    st = item.get("status", {})
    return {
        "name": item["metadata"].get("name", ""),
        "phase": st.get("phase", "New"),
        "backup": item.get("spec", {}).get("backupName"),
        "created_at": item["metadata"].get("creationTimestamp", ""),
        "completed_at": st.get("completionTimestamp", ""),
    }


def _collect_demo_status_sync() -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        rollout_f = pool.submit(_k8s_get_json, f"{ROLLOUTS_API}/rollouts/{ROLLOUT}")
        runs_f = pool.submit(_k8s_get_json, f"{ROLLOUTS_API}/analysisruns")
        pods_f = pool.submit(_k8s_get_json, f"/api/v1/namespaces/{NAMESPACE}/pods")
        backups_f = pool.submit(_k8s_get_json, f"{VELERO_API}/backups")
        restores_f = pool.submit(_k8s_get_json, f"{VELERO_API}/restores")
        traffic_f = pool.submit(_prom_vector, TRAFFIC_QUERY)
        shop_f = pool.submit(_http_ok, f"{SHOP_BASE_URL}/ready")
        orders_f = pool.submit(_http_json, f"{SHOP_BASE_URL}/api/orders")

    pods_raw = pods_f.result()
    pods = (pods_raw or {}).get("items", [])
    orders = orders_f.result()
    rollout_raw = rollout_f.result()

    rollout = stable = canary = None
    if rollout_raw:
        st = rollout_raw.get("status", {})
        stable_hash = st.get("stableRS", "")
        current_hash = st.get("currentPodHash", "")
        rollout = {
            "phase": st.get("phase", "Unknown"),
            "message": st.get("message", ""),
            "aborted": bool(st.get("abort")),
            "in_progress": bool(stable_hash and current_hash != stable_hash)
            and not st.get("abort"),
        }
        traffic = traffic_f.result()
        if stable_hash:
            stable = _build_version(stable_hash, pods, traffic)
        if current_hash and current_hash != stable_hash:
            canary = _build_version(current_hash, pods, traffic)

    return {
        # False means "cannot see the cluster", which is different from "the shop is gone"
        "cluster_visible": pods_raw is not None,
        "rollout": rollout,
        "stable": stable,
        "canary": canary,
        "analysis": _build_analysis((runs_f.result() or {}).get("items", [])),
        "shop": {
            "online": shop_f.result(),
            "pods": len(pods),
            "orders": len(orders) if isinstance(orders, list) else None,
            "orders_capped": isinstance(orders, list) and len(orders) >= ORDERS_PAGE_LIMIT,
        },
        "backup": _build_operation(_latest_for_shop(backups_f.result())),
        "restore": _build_operation(_latest_for_shop(restores_f.result())),
    }


async def collect_demo_status() -> dict[str, Any]:
    return await asyncio.to_thread(_collect_demo_status_sync)
