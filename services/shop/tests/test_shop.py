import os

os.environ["DATABASE_URL"] = "sqlite:///./test_shop.db"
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


def test_health_and_ready(client: TestClient):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200


def test_catalog_and_order_lifecycle(client: TestClient):
    products = client.get("/api/products").json()
    assert len(products) >= 4
    first = products[0]

    create_res = client.post(
        "/api/orders",
        json={"customer_name": "Abai", "product_sku": first["sku"], "quantity": 2},
    )
    assert create_res.status_code == 201
    order = create_res.json()
    assert order["total_kzt"] == first["price_kzt"] * 2
    assert order["status"] == "paid"

    orders = client.get("/api/orders").json()
    assert len(orders) == 1

    del_res = client.delete(f"/api/orders/{order['id']}")
    assert del_res.status_code == 204
    assert client.get("/api/orders").json() == []


def test_metrics_and_fault_injection(client: TestClient):
    client.get("/api/products")
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "http_requests_total" in metrics.text
    assert "novastore_app_info" in metrics.text

    settings.FAULT_RATE = 1.0
    res = client.get("/api/products")
    assert res.status_code == 500
