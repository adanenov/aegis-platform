import os

# Use an isolated SQLite database for fast unit tests
os.environ["DATABASE_URL"] = "sqlite:///./test_aegis.db"
os.environ["APP_VERSION"] = "1.0.0-test"
os.environ["FAULT_RATE"] = "0.0"

import pytest
from fastapi.testclient import TestClient

from src.config import settings
from src.database import Base, engine
from src.main import app


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    settings.FAULT_RATE = 0.0
    settings.FAULT_LATENCY_MS = 0
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_health(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["version"] == "1.0.0-test"


def test_ready(client: TestClient):
    res = client.get("/ready")
    assert res.status_code == 200
    assert res.json()["status"] == "ready"


def test_metrics_endpoint(client: TestClient):
    client.get("/health")
    res = client.get("/metrics")
    assert res.status_code == 200
    assert "http_requests_total" in res.text
    assert "aegis_app_info" in res.text


def test_crud_lifecycle(client: TestClient):
    # Create
    create_res = client.post(
        "/api/items",
        json={"title": "Verify Velero backup", "severity": "warning"},
    )
    assert create_res.status_code == 201
    created = create_res.json()
    item_id = created["id"]
    assert created["status"] == "open"

    # Read
    list_res = client.get("/api/items")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1

    # Update
    patch_res = client.patch(f"/api/items/{item_id}", json={"status": "resolved"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "resolved"

    # Delete
    del_res = client.delete(f"/api/items/{item_id}")
    assert del_res.status_code == 204
    assert client.get("/api/items").json() == []


def test_fault_injection(client: TestClient):
    settings.FAULT_RATE = 1.0
    res = client.get("/api/items")
    assert res.status_code == 500
    assert "Injected fault" in res.json()["detail"]


def test_platform_status_endpoint(client: TestClient, monkeypatch):
    monkeypatch.setattr("src.platform_status._http_ok", lambda *_args, **_kwargs: False)
    res = client.get("/api/platform/status")
    assert res.status_code == 200
    body = res.json()
    assert body["app"]["version"] == "1.0.0-test"
    assert body["services"]["postgres"] == "online"
    assert "metrics" in body


def test_platform_sre_endpoint(client: TestClient, monkeypatch):
    monkeypatch.setattr("src.platform_status._k8s_get_json", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("src.platform_status._http_json", lambda *_args, **_kwargs: None)
    res = client.get("/api/platform/sre")
    assert res.status_code == 200
    body = res.json()
    assert body["backups"] == []
    assert body["analysis_runs"] == []
    assert body["alerts"] == []


def test_alertmanager_webhook_lifecycle(client: TestClient):
    firing_payload = {
        "status": "firing",
        "alerts": [
            {
                "status": "firing",
                "labels": {"alertname": "Watchdog", "severity": "none"},
                "annotations": {"summary": "Heartbeat"},
            },
            {
                "status": "firing",
                "labels": {"alertname": "AegisHighErrorRate", "severity": "critical"},
                "annotations": {"summary": "5xx > 5%"},
            },
        ],
    }

    # First firing creates 1 incident and ignores Watchdog
    r1 = client.post("/api/alerts/webhook", json=firing_payload)
    assert r1.status_code == 200
    assert r1.json() == {"created": 1, "resolved": 0, "ignored": 1}

    # Duplicate firing does not create duplicates
    r2 = client.post("/api/alerts/webhook", json=firing_payload)
    assert r2.status_code == 200
    assert r2.json() == {"created": 0, "resolved": 0, "ignored": 1}

    items = client.get("/api/items").json()
    assert len(items) == 1
    assert items[0]["title"].startswith("[AUTO] AegisHighErrorRate:")
    assert items[0]["severity"] == "critical"
    assert items[0]["status"] == "open"

    # Resolved closes the open auto-incident
    resolved_payload = {
        "status": "resolved",
        "alerts": [
            {
                "status": "resolved",
                "labels": {"alertname": "AegisHighErrorRate", "severity": "critical"},
                "annotations": {"summary": "5xx > 5%"},
            }
        ],
    }
    r3 = client.post("/api/alerts/webhook", json=resolved_payload)
    assert r3.status_code == 200
    assert r3.json() == {"created": 0, "resolved": 1, "ignored": 0}
    assert client.get("/api/items").json()[0]["status"] == "resolved"


def _demo_pod(pod_hash: str, fault: str) -> dict:
    return {
        "metadata": {
            "name": f"novastore-shop-{pod_hash}-x",
            "labels": {"rollouts-pod-template-hash": pod_hash},
        },
        "spec": {"containers": [{"env": [{"name": "FAULT_RATE", "value": fault}]}]},
        "status": {"conditions": [{"type": "Ready", "status": "True"}]},
    }


def test_platform_demo_bad_canary(client: TestClient, monkeypatch):
    def fake_k8s(path, *_args, **_kwargs):
        if path.endswith("/rollouts/novastore-shop"):
            return {"status": {"phase": "Degraded", "abort": True, "stableRS": "aaa",
                               "currentPodHash": "bbb"}}
        if path.endswith("/pods"):
            return {"items": [_demo_pod("aaa", "0.0"), _demo_pod("bbb", "0.8")]}
        if path.endswith("/analysisruns"):
            return {"items": [{
                "metadata": {"name": "run", "creationTimestamp": "2026-01-01T00:00:00Z",
                             "labels": {"rollouts-pod-template-hash": "bbb"}},
                "status": {"phase": "Failed", "metricResults": [
                    {"name": "canary-traffic", "measurements": [{"phase": "Successful"}]},
                    {"name": "error-rate-5xx", "measurements": [
                        {"phase": "Failed", "value": "[]"},
                        {"phase": "Failed", "value": "[0.74]"},
                    ]},
                ]},
            }]}
        if path.endswith("/backups"):
            return {"items": [
                {"metadata": {"name": "app-only", "creationTimestamp": "2026-01-03T00:00:00Z"},
                 "spec": {"includedNamespaces": ["app"]}},
                {"metadata": {"name": "shop-1", "creationTimestamp": "2026-01-02T00:00:00Z"},
                 "spec": {"includedNamespaces": ["shop"]}, "status": {"phase": "Completed"}},
            ]}
        return {"items": []}

    def row(pod_hash, code, rate):
        return {"metric": {"pod": f"novastore-shop-{pod_hash}-x", "status": code},
                "value": [0, str(rate)]}

    monkeypatch.setattr("src.demo_status._k8s_get_json", fake_k8s)
    monkeypatch.setattr("src.demo_status._http_ok", lambda *_a, **_k: True)
    monkeypatch.setattr("src.demo_status._http_json", lambda *_a, **_k: [{"id": 1}])
    monkeypatch.setattr(
        "src.demo_status._prom_vector",
        lambda *_a: [row("aaa", "200", 5), row("bbb", "200", 1), row("bbb", "500", 4)],
    )

    body = client.get("/api/platform/demo").json()
    assert body["rollout"]["aborted"] is True
    assert body["stable"]["error_rate_pct"] == 0.0
    assert body["canary"]["error_rate_pct"] == 80.0
    assert [m["value"] for m in body["analysis"]["measurements"]] == [None, 0.74]
    assert body["backup"]["name"] == "shop-1"
    assert body["restore"] is None
    assert body["shop"]["orders"] == 1


def test_platform_demo_outside_cluster(client: TestClient, monkeypatch):
    monkeypatch.setattr("src.demo_status._k8s_get_json", lambda *_a, **_k: None)
    monkeypatch.setattr("src.demo_status._http_json", lambda *_a, **_k: None)
    monkeypatch.setattr("src.demo_status._http_ok", lambda *_a, **_k: False)
    body = client.get("/api/platform/demo").json()
    assert body["cluster_visible"] is False
    assert body["rollout"] is None
    assert body["shop"]["orders"] is None
