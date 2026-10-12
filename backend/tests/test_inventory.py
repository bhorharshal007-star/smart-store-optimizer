"""Behavioral checks against a fresh temporary SQLite database per test."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
import pytest

from app.main import MAX_QUANTITY, create_app, detect_low_stock


@pytest.fixture
def database_path(tmp_path):
    return tmp_path / "inventory.db"


@pytest.fixture
def client(database_path):
    with TestClient(create_app(f"sqlite:///{database_path.as_posix()}")) as test_client:
        yield test_client


@pytest.mark.parametrize("quantity,expected", [
    (9, "LOW STOCK"), (10, "SUFFICIENT STOCK"), (11, "SUFFICIENT STOCK"),
])
def test_stock_boundary_algorithm(quantity, expected):
    assert detect_low_stock(quantity, 10) == expected


def test_exact_demo_seed_summary_and_alerts(client):
    assert client.get("/api/health").json()["database"] == "connected"
    products = client.get("/api/products").json()
    assert [(p["name"], p["price"], p["quantity"], p["min_threshold"]) for p in products] == [
        ("Wireless Mouse", 599, 25, 10), ("Keyboard", 999, 5, 10),
        ("Headphones", 1499, 18, 10), ("USB Cable", 199, 3, 10),
        ("Laptop Stand", 899, 12, 10),
    ]
    assert client.get("/api/summary").json() == {
        "total_products": 5, "total_units": 63, "low_stock_count": 2,
        "healthy_count": 3, "inventory_value": 58337,
    }
    low_stock = {p["name"]: p for p in client.get("/api/low-stock").json()}
    assert set(low_stock) == {"Keyboard", "USB Cable"}
    assert low_stock["Keyboard"]["restock_quantity"] == 5
    assert low_stock["USB Cable"]["restock_quantity"] == 7
    assert all(p["severity"] == "warning" for p in low_stock.values())


@pytest.mark.parametrize("quantity,expected,low_count,severity", [
    (9, "LOW STOCK", 3, "warning"),
    (10, "SUFFICIENT STOCK", 2, "healthy"),
    (11, "SUFFICIENT STOCK", 2, "healthy"),
    (0, "LOW STOCK", 3, "critical"),
])
def test_update_stock_changes_persisted_alerts_metrics_and_activity(client, quantity, expected, low_count, severity):
    before_count = len(client.get("/api/activity").json())
    response = client.patch("/api/products/1", json={"quantity": quantity})
    assert response.status_code == 200
    updated = response.json()
    assert updated["status"] == expected
    assert updated["severity"] == severity
    assert updated["restock_quantity"] == max(0, 10 - quantity)
    assert client.get("/api/products").json()[0]["quantity"] == quantity
    assert client.get("/api/summary").json()["low_stock_count"] == low_count
    assert client.get("/api/summary").json()["total_units"] == 38 + quantity
    assert len(client.get("/api/low-stock").json()) == low_count
    activity = client.get("/api/activity").json()
    assert len(activity) == before_count + 1
    assert activity[0]["action"] == "updated"
    assert activity[0]["before"]["quantity"] == 25
    assert activity[0]["after"]["quantity"] == quantity


def test_full_crud_prices_thresholds_and_exact_paise_storage(client, database_path):
    response = client.post("/api/products", json={
        "name": "  HDMI Cable  ", "price": 123.45, "quantity": 4, "min_threshold": 5,
    })
    assert response.status_code == 201
    product = response.json()
    product_id = product["id"]
    assert product["name"] == "HDMI Cable"
    assert product["inventory_value"] == 493.8
    with sqlite3.connect(database_path) as db:
        assert db.execute("SELECT price_cents FROM products WHERE id=?", (product_id,)).fetchone()[0] == 12345
    updated = client.patch(f"/api/products/{product_id}", json={
        "name": "HDMI Adapter", "price": 199.99, "quantity": 8, "min_threshold": 8,
    }).json()
    assert updated["price"] == 199.99
    assert updated["status"] == "SUFFICIENT STOCK"
    assert updated["inventory_value"] == 1599.92
    assert client.delete(f"/api/products/{product_id}").status_code == 204
    assert len(client.get("/api/products").json()) == 5
    event = client.get("/api/activity").json()[0]
    assert event["action"] == "deleted"
    assert event["product_name"] == "HDMI Adapter"
    assert event["before"]["quantity"] == 8


def test_restock_adds_units_and_updates_alerts_metrics_and_activity(client, database_path):
    before_events = client.get("/api/activity").json()
    response = client.post("/api/products/2/restock", json={"quantity": 5})
    assert response.status_code == 200
    product = response.json()
    assert product["quantity"] == 10
    assert product["status"] == "SUFFICIENT STOCK"
    assert product["severity"] == "healthy"
    assert product["restock_quantity"] == 0
    assert product["inventory_value"] == 9990
    assert client.get("/api/summary").json() == {
        "total_products": 5, "total_units": 68, "low_stock_count": 1,
        "healthy_count": 4, "inventory_value": 63332,
    }
    assert [p["id"] for p in client.get("/api/low-stock").json()] == [4]
    events = client.get("/api/activity").json()
    assert len(events) == len(before_events) + 1
    assert events[0]["action"] == "restocked"
    assert events[0]["product_id"] == 2
    assert events[0]["product_name"] == "Keyboard"
    assert events[0]["before"]["quantity"] == 5
    assert events[0]["before"]["inventory_value"] == 4995
    assert events[0]["before"]["status"] == "LOW STOCK"
    assert events[0]["after"] == product
    with sqlite3.connect(database_path) as db:
        assert db.execute("SELECT quantity FROM products WHERE id=2").fetchone()[0] == 10
        assert db.execute("SELECT action FROM activity ORDER BY id DESC LIMIT 1").fetchone()[0] == "restocked"


@pytest.mark.parametrize("body", [
    {}, {"quantity": 0}, {"quantity": -1}, {"quantity": 1.5},
    {"quantity": True}, {"quantity": "4"}, {"quantity": None},
    {"quantity": MAX_QUANTITY + 1}, {"quantity": 2, "surprise": True},
])
def test_restock_rejects_invalid_input_without_mutation(client, body):
    products = client.get("/api/products").json()
    events = client.get("/api/activity").json()
    assert client.post("/api/products/2/restock", json=body).status_code == 422
    assert client.get("/api/products").json() == products
    assert client.get("/api/activity").json() == events


def test_restock_missing_product_and_quantity_limit(client):
    events = client.get("/api/activity").json()
    response = client.post("/api/products/999/restock", json={"quantity": 1})
    assert response.status_code == 404
    assert response.json()["detail"] == "Product not found"
    assert client.get("/api/activity").json() == events
    allowed = client.post("/api/products/2/restock", json={"quantity": MAX_QUANTITY - 5})
    assert allowed.status_code == 200
    assert allowed.json()["quantity"] == MAX_QUANTITY
    products = client.get("/api/products").json()
    events = client.get("/api/activity").json()
    rejected = client.post("/api/products/2/restock", json={"quantity": 1})
    assert rejected.status_code == 409
    assert "1,000,000" in rejected.json()["detail"]
    assert client.get("/api/products").json() == products
    assert client.get("/api/activity").json() == events


def test_simultaneous_restocks_preserve_all_deliveries_and_ordered_audit(client):
    barrier = Barrier(8)

    def receive_delivery(_):
        barrier.wait(timeout=10)
        return client.post("/api/products/2/restock", json={"quantity": 3})

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(receive_delivery, range(8)))
    assert all(response.status_code == 200 for response in responses)
    assert sorted(response.json()["quantity"] for response in responses) == list(range(8, 30, 3))
    assert next(p for p in client.get("/api/products").json() if p["id"] == 2)["quantity"] == 29
    events = list(reversed([e for e in client.get("/api/activity").json() if e["action"] == "restocked"]))
    assert [(e["before"]["quantity"], e["after"]["quantity"]) for e in events] == [
        (quantity, quantity + 3) for quantity in range(5, 29, 3)
    ]
    assert client.get("/api/summary").json()["total_units"] == 87


def test_restock_rolls_back_if_recording_activity_fails(client, monkeypatch):
    products = client.get("/api/products").json()
    events = client.get("/api/activity").json()

    def fail_activity(*args, **kwargs):
        raise RuntimeError("Simulated activity failure")

    monkeypatch.setattr("app.main.record_activity", fail_activity)
    with pytest.raises(RuntimeError, match="Simulated activity failure"):
        client.post("/api/products/2/restock", json={"quantity": 5})
    assert client.get("/api/products").json() == products
    assert client.get("/api/activity").json() == events


def test_restock_and_its_activity_survive_app_restart(database_path):
    url = f"sqlite:///{database_path.as_posix()}"
    with TestClient(create_app(url)) as first:
        assert first.post("/api/products/2/restock", json={"quantity": 5}).status_code == 200
        products = first.get("/api/products").json()
        events = first.get("/api/activity").json()
        summary = first.get("/api/summary").json()
    with TestClient(create_app(url)) as restarted:
        assert restarted.get("/api/products").json() == products
        assert restarted.get("/api/activity").json() == events
        assert restarted.get("/api/summary").json() == summary


@pytest.mark.parametrize("field,value", [
    ("quantity", -1), ("quantity", 1.5), ("quantity", True), ("quantity", "4"),
    ("quantity", 1000001), ("min_threshold", -1), ("min_threshold", 1.5),
    ("price", -0.01), ("price", "NaN"), ("price", "Infinity"),
    ("price", 10000000.01), ("price", 1.001), ("price", True),
    ("name", " "), ("name", "invalid\nname"), ("name", "a" * 121),
])
def test_invalid_input_rejected_without_mutation(client, field, value):
    before_products = client.get("/api/products").json()
    before_activity = client.get("/api/activity").json()
    assert client.patch("/api/products/1", json={field: value}).status_code == 422
    body = {"name": "Test", "price": 10, "quantity": 3, "min_threshold": 5, field: value}
    assert client.post("/api/products", json=body).status_code == 422
    assert client.get("/api/products").json() == before_products
    assert client.get("/api/activity").json() == before_activity


def test_empty_null_and_unknown_updates_rejected(client):
    for patch in ({}, {"quantity": None}, {"surprise": 1}):
        assert client.patch("/api/products/1", json=patch).status_code == 422
    assert client.patch("/api/products/999", json={"quantity": 4}).status_code == 404
    assert client.delete("/api/products/999").status_code == 404


def test_zero_threshold_boundary_and_noop_update(client):
    before_activity_count = len(client.get("/api/activity").json())
    assert client.patch("/api/products/1", json={"quantity": 25}).status_code == 200
    assert len(client.get("/api/activity").json()) == before_activity_count
    product = client.patch("/api/products/1", json={"quantity": 0, "min_threshold": 0, "price": 0}).json()
    assert product["status"] == "SUFFICIENT STOCK"
    assert product["restock_quantity"] == 0
    assert product["inventory_value"] == 0
    assert product["severity"] == "critical"  # Stockout severity is independent of alert threshold.


def test_deleted_product_ids_are_never_reused(client):
    assert client.delete("/api/products/5").status_code == 204
    response = client.post("/api/products", json={"name": "New Item", "price": 1, "quantity": 1})
    assert response.status_code == 201
    assert response.json()["id"] > 5


def test_database_persistence_after_app_restart(database_path):
    url = f"sqlite:///{database_path.as_posix()}"
    with TestClient(create_app(url)) as first:
        first.patch("/api/products/1", json={"quantity": 2, "price": 600.25})
        first.delete("/api/products/2")
        before = first.get("/api/products").json()
        events = first.get("/api/activity").json()
    with TestClient(create_app(url)) as restarted:
        assert restarted.get("/api/products").json() == before
        assert restarted.get("/api/activity").json() == events
        assert restarted.get("/api/summary").json()["total_products"] == 4


def test_deliberately_empty_inventory_does_not_reseed_after_restart(database_path):
    url = f"sqlite:///{database_path.as_posix()}"
    with TestClient(create_app(url)) as first:
        for product in first.get("/api/products").json():
            assert first.delete(f"/api/products/{product['id']}").status_code == 204
    with TestClient(create_app(url)) as restarted:
        assert restarted.get("/api/products").json() == []
        assert restarted.get("/api/summary").json()["total_units"] == 0
        assert len(restarted.get("/api/activity").json()) == 10


def test_simulation_calculates_projections_without_database_or_history_mutation(client):
    before_products = client.get("/api/products").json()
    before_activity = client.get("/api/activity").json()
    before_summary = client.get("/api/summary").json()
    response = client.post("/api/simulate", json={"sales": [
        {"product_id": 1, "quantity": 20}, {"product_id": 3, "quantity": 100},
    ]})
    assert response.status_code == 200
    simulation = response.json()
    assert simulation["simulation"] is True
    assert simulation["low_stock_count"] == 4
    assert simulation["total_remaining_units"] == 25
    mouse, headphones = simulation["products"][0], simulation["products"][2]
    assert mouse["quantity"] == 25
    assert mouse["projected_quantity"] == 5
    assert mouse["projected_status"] == "LOW STOCK"
    assert mouse["projected_restock_quantity"] == 5
    assert headphones["projected_quantity"] == 0
    assert headphones["unmet_demand"] == 82
    assert headphones["projected_severity"] == "critical"
    assert client.get("/api/products").json() == before_products
    assert client.get("/api/activity").json() == before_activity
    assert client.get("/api/summary").json() == before_summary


def test_simulation_empty_boundary_and_bad_input(client):
    assert client.post("/api/simulate", json={"sales": []}).json()["total_remaining_units"] == 63
    boundary = client.post("/api/simulate", json={"sales": [{"product_id": 1, "quantity": 15}]}).json()
    assert boundary["products"][0]["projected_status"] == "SUFFICIENT STOCK"
    assert client.post("/api/simulate", json={"sales": [{"product_id": 1, "quantity": -1}]}).status_code == 422
    assert client.post("/api/simulate", json={"sales": [{"product_id": 999, "quantity": 1}]}).status_code == 404
    assert client.post("/api/simulate", json={"sales": [
        {"product_id": 1, "quantity": 1}, {"product_id": 1, "quantity": 2},
    ]}).status_code == 422


def test_cors_allows_local_frontend(client):
    response = client.options("/api/products", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "PATCH",
        "Access-Control-Request-Headers": "content-type",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
