"""Inventory behavior over versioned Blob snapshots, with no external services."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
from threading import Barrier, Lock

from fastapi.testclient import TestClient
import pytest

from app.blob_transport import BlobConflict, BlobSnapshot, BlobStorageError
from app.main import create_app


class FakeBlobStore:
    """Thread-safe, versioned remote object with injectable transport/CAS failures."""

    def __init__(self, data):
        self.data = data
        self.revision = 1
        self.read_attempts = 0
        self.write_attempts = 0
        self.successful_writes = 0
        self.conflicts = 0
        self.read_delay = 0
        self.fail_reads = False
        self.fail_writes = False
        self.always_conflict = False
        self.replacement_on_conflict = None
        self._lock = Lock()

    @property
    def etag(self):
        return f'"revision-{self.revision}"'

    async def read(self):
        with self._lock:
            self.read_attempts += 1
            if self.fail_reads:
                raise BlobStorageError("private transport details must not leak")
            result = None if self.data is None else BlobSnapshot(data=self.data, etag=self.etag)
        if self.read_delay:
            await asyncio.sleep(self.read_delay)
        return result

    async def write(self, data, expected_etag):
        with self._lock:
            self.write_attempts += 1
            if self.fail_writes:
                raise BlobStorageError("private transport details must not leak")
            if self.replacement_on_conflict is not None:
                self.data = self.replacement_on_conflict
                self.replacement_on_conflict = None
                self.revision += 1
                self.conflicts += 1
                raise BlobConflict("Another request saved its update first")
            if self.always_conflict or expected_etag != self.etag:
                self.conflicts += 1
                raise BlobConflict("Snapshot version changed")
            self.data = bytes(data)
            self.revision += 1
            self.successful_writes += 1
            return self.etag


@pytest.fixture(autouse=True)
def local_environment(monkeypatch):
    for name in ("DATABASE_URL", "VERCEL", "INVENTORY_STORAGE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def seed_bytes(tmp_path):
    source = tmp_path / "seed.db"
    with TestClient(create_app(f"sqlite:///{source.as_posix()}")) as client:
        assert client.get("/api/summary").json()["total_units"] == 63
    return source.read_bytes()


@pytest.fixture
def store(seed_bytes):
    return FakeBlobStore(seed_bytes)


@pytest.fixture
def client(store):
    with TestClient(create_app(blob_store=store)) as test_client:
        yield test_client


def get_json(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def query_snapshot(data, sql, parameters=()):
    """Inspect the bytes accepted by remote storage, independent of API caches."""
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.deserialize(data)
        return connection.execute(sql, parameters).fetchall()


def test_blob_seed_metrics_alerts_and_reads_do_not_upload(client, store, seed_bytes):
    assert get_json(client, "/api/health")["database"] == "connected"
    assert get_json(client, "/api/summary") == {
        "total_products": 5, "total_units": 63, "low_stock_count": 2,
        "healthy_count": 3, "inventory_value": 58337,
    }
    assert [p["name"] for p in get_json(client, "/api/products")] == [
        "Wireless Mouse", "Keyboard", "Headphones", "USB Cable", "Laptop Stand",
    ]
    assert [(p["name"], p["restock_quantity"]) for p in get_json(client, "/api/low-stock")] == [
        ("USB Cable", 7), ("Keyboard", 5),
    ]
    assert len(get_json(client, "/api/activity")) == 5
    assert store.write_attempts == 0
    assert store.data == seed_bytes


def test_blob_crud_money_restock_and_activity_are_persisted(client, store):
    response = client.post("/api/products", json={
        "name": "  HDMI Cable  ", "price": "149.50", "quantity": 2, "min_threshold": 5,
    })
    assert response.status_code == 201
    created = response.json()
    product_id = created["id"]
    assert created["name"] == "HDMI Cable"
    assert created["inventory_value"] == 299
    assert query_snapshot(store.data, "SELECT price_cents, quantity FROM products WHERE id=?", (product_id,)) == [(14950, 2)]
    response = client.patch(f"/api/products/{product_id}", json={"name": "HDMI Adapter"})
    assert response.status_code == 200
    assert response.json()["name"] == "HDMI Adapter"
    response = client.post(f"/api/products/{product_id}/restock", json={"quantity": 3})
    assert response.status_code == 200
    restocked = response.json()
    assert restocked["quantity"] == 5
    assert restocked["inventory_value"] == 747.5
    assert restocked["status"] == "SUFFICIENT STOCK"
    assert restocked["severity"] == "healthy"
    assert restocked["restock_quantity"] == 0
    assert product_id not in [p["id"] for p in get_json(client, "/api/low-stock")]
    assert get_json(client, "/api/summary")["total_units"] == 68
    assert client.delete(f"/api/products/{product_id}").status_code == 204
    assert len(get_json(client, "/api/products")) == 5
    assert query_snapshot(store.data, "SELECT id FROM products WHERE id=?", (product_id,)) == []
    events = [e for e in get_json(client, "/api/activity") if e["product_id"] == product_id]
    assert [e["action"] for e in events] == ["deleted", "restocked", "updated", "created"]
    assert events[0]["before"] == restocked and events[0]["after"] is None
    assert events[1]["before"]["quantity"] == 2
    assert events[1]["after"]["quantity"] == 5
    assert store.successful_writes == 4


def test_blob_simulation_invalid_requests_and_noop_patches_never_upload(client, store, seed_bytes):
    before = get_json(client, "/api/activity")
    response = client.post("/api/simulate", json={"sales": [{"product_id": 2, "quantity": 8}]})
    assert response.status_code == 200
    projected = next(p for p in response.json()["products"] if p["id"] == 2)
    assert projected["quantity"] == 5
    assert projected["projected_quantity"] == 0
    assert projected["unmet_demand"] == 3
    assert client.patch("/api/products/2", json={"quantity": 5}).status_code == 200
    assert client.patch("/api/products/2", json={}).status_code == 422
    assert client.patch("/api/products/2", json={"price": "1.001"}).status_code == 422
    assert client.post("/api/products/2/restock", json={"quantity": 0}).status_code == 422
    assert client.post("/api/products/2/restock", json={"quantity": 1_000_000}).status_code == 409
    assert client.delete("/api/products/999").status_code == 404
    assert get_json(client, "/api/activity") == before
    assert store.write_attempts == 0
    assert store.data == seed_bytes


def test_blob_concurrent_deliveries_preserve_all_units_and_correct_history(client, store):
    barrier = Barrier(8)
    store.read_delay = 0.01

    def receive_delivery(_):
        barrier.wait(timeout=20)
        return client.post("/api/products/2/restock", json={"quantity": 3})

    with ThreadPoolExecutor(max_workers=8) as workers:
        responses = list(workers.map(receive_delivery, range(8)))
    assert [response.status_code for response in responses] == [200] * 8
    assert sorted(response.json()["quantity"] for response in responses) == list(range(8, 30, 3))
    assert query_snapshot(store.data, "SELECT quantity FROM products WHERE id=2") == [(29,)]
    events = list(reversed([e for e in get_json(client, "/api/activity") if e["action"] == "restocked"]))
    assert [(e["before"]["quantity"], e["after"]["quantity"]) for e in events] == [
        (quantity, quantity + 3) for quantity in range(5, 29, 3)
    ]
    assert store.successful_writes == 8
    assert get_json(client, "/api/summary")["total_units"] == 87


def test_blob_conflict_replays_against_latest_saved_inventory_and_history(client, store, seed_bytes, tmp_path):
    competing_file = tmp_path / "competing.db"
    competing_file.write_bytes(seed_bytes)
    with TestClient(create_app(f"sqlite:///{competing_file.as_posix()}")) as competing:
        assert competing.patch("/api/products/2", json={"quantity": 20}).status_code == 200
    store.replacement_on_conflict = competing_file.read_bytes()

    response = client.post("/api/products/2/restock", json={"quantity": 3})
    assert response.status_code == 200
    assert response.json()["quantity"] == 23
    assert store.conflicts == 1
    assert store.write_attempts == 2
    assert store.successful_writes == 1
    assert query_snapshot(store.data, "SELECT quantity FROM products WHERE id=2") == [(23,)]
    events = get_json(client, "/api/activity")
    assert len(events) == 7
    assert [e["action"] for e in events[:2]] == ["restocked", "updated"]
    assert events[0]["before"]["quantity"] == 20
    assert events[0]["after"]["quantity"] == 23
    assert events[1]["before"]["quantity"] == 5
    assert events[1]["after"]["quantity"] == 20


def test_blob_empty_inventory_and_history_survive_new_app_instances(store):
    with TestClient(create_app(blob_store=store)) as first:
        assert first.post("/api/products/2/restock", json={"quantity": 5}).status_code == 200
        products = get_json(first, "/api/products")
        for product in products:
            assert first.delete(f"/api/products/{product['id']}").status_code == 204
        events = get_json(first, "/api/activity")
        assert len(events) == 11
    saved_bytes = store.data
    saved_writes = store.successful_writes
    with TestClient(create_app(blob_store=store)) as restarted:
        assert get_json(restarted, "/api/products") == []
        assert get_json(restarted, "/api/low-stock") == []
        assert get_json(restarted, "/api/summary") == {
            "total_products": 0, "total_units": 0, "low_stock_count": 0,
            "healthy_count": 0, "inventory_value": 0,
        }
        assert get_json(restarted, "/api/activity") == events
    assert store.successful_writes == saved_writes
    assert store.data == saved_bytes


def test_blob_storage_failure_never_returns_success_or_leaks_uncommitted_inventory(client, store, seed_bytes):
    store.fail_writes = True
    response = client.post("/api/products/2/restock", json={"quantity": 5})
    assert response.status_code == 503
    assert "private transport details" not in response.text
    assert store.write_attempts == 1
    assert store.successful_writes == 0
    assert store.data == seed_bytes
    store.fail_writes = False
    assert next(p for p in get_json(client, "/api/products") if p["id"] == 2)["quantity"] == 5
    assert len(get_json(client, "/api/activity")) == 5


def test_blob_exhausted_conflicts_return_409_without_overwriting_remote_data(client, store, seed_bytes, monkeypatch):
    monkeypatch.setattr("app.blob_inventory.MAX_WRITE_ATTEMPTS", 2)
    store.always_conflict = True
    response = client.post("/api/products/2/restock", json={"quantity": 3})
    assert response.status_code == 409
    assert store.write_attempts == 2
    assert store.successful_writes == 0
    assert store.data == seed_bytes
    assert next(p for p in get_json(client, "/api/products") if p["id"] == 2)["quantity"] == 5


@pytest.mark.parametrize("data", [None, b"not a SQLite database", b"SQLite format 3\x00" + b"\x00" * 100],
                         ids=["missing", "not_sqlite", "corrupt_sqlite"])
def test_blob_missing_or_corrupt_snapshot_is_unavailable_without_reseeding(data):
    broken_store = FakeBlobStore(data)
    with TestClient(create_app(blob_store=broken_store)) as broken:
        assert broken.get("/api/products").status_code == 503
        assert broken.post("/api/products/2/restock", json={"quantity": 1}).status_code == 503
    assert broken_store.write_attempts == 0
    assert broken_store.data == data


def test_blob_read_transport_failure_returns_503_without_writes(client, store, seed_bytes):
    store.fail_reads = True
    response = client.get("/api/health")
    assert response.status_code == 503
    assert "private transport details" not in response.text
    assert store.write_attempts == 0
    assert store.data == seed_bytes


def test_blob_vercel_mode_works_without_database_url_and_keeps_explicit_sqlite_guard(store, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("INVENTORY_STORAGE", "vercel_blob")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr("app.blob_transport.VercelBlobStore.from_env", lambda: store)
    with TestClient(create_app()) as deployed:
        assert get_json(deployed, "/api/summary")["total_units"] == 63
        assert deployed.post("/api/products/2/restock", json={"quantity": 5}).status_code == 200
    with TestClient(create_app(blob_store=store)) as injected:
        assert next(p for p in get_json(injected, "/api/products") if p["id"] == 2)["quantity"] == 10
    with pytest.raises(RuntimeError):
        create_app("sqlite:///:memory:")
