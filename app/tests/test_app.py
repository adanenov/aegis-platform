import os
import time

# Use an isolated SQLite database for fast unit tests
os.environ["DATABASE_URL"] = "sqlite:///./test_aegis.db"
os.environ["APP_VERSION"] = "1.0.0-test"
os.environ["FAULT_RATE"] = "0.0"
os.environ["ADMIN_PASSWORD"] = "test-password"
os.environ["SESSION_KEY"] = "test-session-key"
os.environ["WEBHOOK_TOKEN"] = "test-webhook-token"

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


@pytest.fixture
def admin(client: TestClient):
    assert client.post("/api/auth/login", json={"password": "test-password"}).status_code == 200
    return client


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


def test_crud_lifecycle(admin: TestClient):
    client = admin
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
    client.headers["Authorization"] = "Bearer test-webhook-token"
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


WRITES = [
    ("POST", "/api/items", {"title": "x"}),
    ("PATCH", "/api/items/1", {"status": "resolved"}),
    ("DELETE", "/api/items/1", None),
    ("POST", "/api/platform/test-shop", None),
    ("POST", "/api/alerts/webhook", {"alerts": []}),
]


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_changes_need_login(client: TestClient, method, path, body):
    assert client.request(method, path, json=body).status_code == 401
    client.cookies.set("aegis_session", "9999999999.forged")
    assert client.request(method, path, json=body).status_code == 401


def test_every_write_route_is_protected():
    open_routes = {"/api/auth/login", "/api/auth/logout"}
    listed = {(m, p.replace("/1", "/{item_id}")) for m, p, _ in WRITES}
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            if method != "get" and path not in open_routes:
                assert (method.upper(), path) in listed, f"{method} {path} has no login test"


def test_viewing_is_public(client: TestClient):
    assert client.get("/api/items").status_code == 200
    assert client.get("/api/auth/me").json() == {"admin": False, "login_available": True}


def test_login_logout(client: TestClient, monkeypatch):
    monkeypatch.setattr("src.auth.FAILED_LOGIN_DELAY", 0)
    assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
    res = client.post("/api/auth/login", json={"password": "test-password"})
    assert res.status_code == 200
    assert "HttpOnly" in res.headers["set-cookie"]
    assert client.get("/api/auth/me").json()["admin"] is True
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").json()["admin"] is False


def test_session_expires_and_follows_password(admin: TestClient, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(settings, "ADMIN_PASSWORD", "changed")
        assert admin.get("/api/auth/me").json()["admin"] is False
    assert admin.get("/api/auth/me").json()["admin"] is True
    now = time.time()
    monkeypatch.setattr("src.auth.time.time", lambda: now + 13 * 3600)
    assert admin.get("/api/auth/me").json()["admin"] is False


def test_cross_site_change_is_rejected(admin: TestClient):
    body = {"title": "x"}
    evil = {"Origin": "http://shop.aegis.localhost:8080"}
    assert admin.post("/api/items", json=body, headers=evil).status_code == 403
    same = {"Origin": "http://testserver"}
    assert admin.post("/api/items", json=body, headers=same).status_code == 201


def test_wrong_webhook_token(client: TestClient):
    client.headers["Authorization"] = "Bearer nope"
    assert client.post("/api/alerts/webhook", json={"alerts": []}).status_code == 401


def test_read_only_without_password(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", "")
    assert client.post("/api/auth/login", json={"password": "x"}).status_code == 503
    assert client.post("/api/items", json={"title": "x"}).status_code == 401
