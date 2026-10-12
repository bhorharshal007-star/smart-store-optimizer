"""Opt-in behavioral parity checks against an explicitly selected test PostgreSQL.

Set TEST_POSTGRES_URL to a *direct* PostgreSQL connection URL, then run
``python -m pytest tests/test_postgres_parity.py -q`` from backend/. The role must
be allowed to create and drop schemas. Transaction poolers may reject the
``options=-csearch_path=...`` startup parameter, so use a direct endpoint.

Each test gets a random schema, with no public-schema fallback. Cleanup drops
only that schema. DATABASE_URL is never used as a test connection or fallback;
without TEST_POSTGRES_URL all tests skip without opening a database connection.
"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from importlib import import_module
import os
import re
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, IntegrityError
from sqlalchemy.orm import sessionmaker


pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL", "").strip(),
    reason="Set TEST_POSTGRES_URL to opt in to disposable-schema PostgreSQL tests",
)


@pytest.fixture
def postgres_url():
    """Own one generated schema; never reset an existing database or schema."""
    explicit_url = os.environ.get("TEST_POSTGRES_URL", "").strip()
    if not explicit_url:
        pytest.skip("TEST_POSTGRES_URL is required; DATABASE_URL is not a fallback")
    try:
        parsed = make_url(explicit_url)
    except (ArgumentError, ValueError, TypeError):
        pytest.fail("TEST_POSTGRES_URL must be a valid PostgreSQL URL", pytrace=False)
    if parsed.get_backend_name() not in {"postgres", "postgresql"}:
        pytest.fail("TEST_POSTGRES_URL must explicitly select PostgreSQL", pytrace=False)

    # Import lazily: ordinary test collection does not require a PostgreSQL driver.
    from app.database import build_engine, normalize_database_url

    schema = f"sso_parity_{uuid4().hex}"
    assert re.fullmatch(r"sso_parity_[0-9a-f]{32}", schema)
    admin_engine = build_engine(explicit_url)
    isolated_engine = None
    created = False
    try:
        with admin_engine.begin() as connection:
            # The identifier is generated above, never supplied by the environment.
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        isolated_url = normalize_database_url(explicit_url).update_query_dict(
            {"options": f"-csearch_path={schema}"},
        ).render_as_string(hide_password=False)
        isolated_engine = build_engine(isolated_url)
        with isolated_engine.connect() as connection:
            assert connection.scalar(text("SELECT current_schema()")) == schema
            assert connection.scalar(text("SELECT current_schemas(false)")) == [schema]
        yield isolated_url
    finally:
        if isolated_engine is not None:
            isolated_engine.dispose()
        try:
            if created:
                with admin_engine.begin() as connection:
                    connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        finally:
            admin_engine.dispose()


@pytest.fixture
def inventory_module(postgres_url, monkeypatch):
    # app.main constructs its module-level app on import. Prevent that unused app
    # from consulting deployment credentials; every app exercised below receives
    # the explicit schema-scoped URL. No server lifespan starts during import.
    with monkeypatch.context() as environment:
        environment.delenv("DATABASE_URL", raising=False)
        environment.delenv("VERCEL", raising=False)
        module = import_module("app.main")
    return module


@pytest.fixture
def postgres_client(postgres_url, inventory_module):
    with TestClient(inventory_module.create_app(postgres_url)) as client:
        yield client


def get_json(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def test_postgres_seed_summary_alerts_and_activity(postgres_client):
    assert get_json(postgres_client, "/api/health")["database"] == "connected"
    products = get_json(postgres_client, "/api/products")
    assert [(p["name"], p["price"], p["quantity"], p["min_threshold"]) for p in products] == [
        ("Wireless Mouse", 599, 25, 10), ("Keyboard", 999, 5, 10),
        ("Headphones", 1499, 18, 10), ("USB Cable", 199, 3, 10),
        ("Laptop Stand", 899, 12, 10),
    ]
    assert get_json(postgres_client, "/api/summary") == {
        "total_products": 5, "total_units": 63, "low_stock_count": 2,
        "healthy_count": 3, "inventory_value": 58337,
    }
    alerts = get_json(postgres_client, "/api/low-stock")
    assert [(p["name"], p["restock_quantity"]) for p in alerts] == [
        ("USB Cable", 7), ("Keyboard", 5),
    ]
    events = get_json(postgres_client, "/api/activity")
    assert len(events) == 5
    by_id = {p["id"]: p for p in products}
    assert all(e["action"] == "seeded" and e["before"] is None for e in events)
    assert all(e["after"] == by_id[e["product_id"]] for e in events)


def test_postgres_crud_exact_money_validation_and_retained_history(postgres_client):
    response = postgres_client.post("/api/products", json={
        "name": "  HDMI Cable  ", "price": "123.45", "quantity": 4, "min_threshold": 5,
    })
    assert response.status_code == 201
    created = response.json()
    product_id = created["id"]
    assert created["name"] == "HDMI Cable"
    assert created["inventory_value"] == 493.8
    with postgres_client.app.state.engine.connect() as connection:
        assert connection.scalar(text("SELECT price_cents FROM products WHERE id = :id"),
                                 {"id": product_id}) == 12345

    response = postgres_client.patch(f"/api/products/{product_id}", json={
        "name": "HDMI Adapter", "price": "199.99", "quantity": 8, "min_threshold": 8,
    })
    assert response.status_code == 200
    updated = response.json()
    assert updated["status"] == "SUFFICIENT STOCK"
    assert updated["inventory_value"] == 1599.92
    with postgres_client.app.state.engine.connect() as connection:
        assert connection.scalar(text("SELECT price_cents FROM products WHERE id = :id"),
                                 {"id": product_id}) == 19999

    before_products = get_json(postgres_client, "/api/products")
    before_events = get_json(postgres_client, "/api/activity")
    for invalid in ({"price": "1.001"}, {"quantity": True}, {"quantity": 1_000_001}):
        assert postgres_client.patch(f"/api/products/{product_id}", json=invalid).status_code == 422
    assert postgres_client.patch(f"/api/products/{product_id}", json={"quantity": 8}).status_code == 200
    assert get_json(postgres_client, "/api/products") == before_products
    assert get_json(postgres_client, "/api/activity") == before_events

    assert postgres_client.delete(f"/api/products/{product_id}").status_code == 204
    assert len(get_json(postgres_client, "/api/products")) == 5
    assert postgres_client.patch(f"/api/products/{product_id}", json={"quantity": 1}).status_code == 404
    events = [e for e in get_json(postgres_client, "/api/activity") if e["product_id"] == product_id]
    assert [e["action"] for e in events] == ["deleted", "updated", "created"]
    assert events[0]["before"] == updated and events[0]["after"] is None
    assert events[1]["before"] == created and events[1]["after"] == updated
    replacement = postgres_client.post("/api/products", json={
        "name": "New item", "price": 1, "quantity": 1,
    })
    assert replacement.status_code == 201
    assert replacement.json()["id"] > product_id


def test_postgres_restock_updates_metrics_and_rejects_overflow(postgres_client, inventory_module):
    response = postgres_client.post("/api/products/2/restock", json={"quantity": 5})
    assert response.status_code == 200
    product = response.json()
    assert product["quantity"] == 10
    assert product["status"] == "SUFFICIENT STOCK"
    assert product["severity"] == "healthy"
    assert product["restock_quantity"] == 0
    assert get_json(postgres_client, "/api/summary") == {
        "total_products": 5, "total_units": 68, "low_stock_count": 1,
        "healthy_count": 4, "inventory_value": 63332,
    }
    assert [p["id"] for p in get_json(postgres_client, "/api/low-stock")] == [4]
    event = get_json(postgres_client, "/api/activity")[0]
    assert event["action"] == "restocked" and event["product_id"] == 2
    assert event["before"]["quantity"] == 5
    assert event["after"] == product

    response = postgres_client.post("/api/products/2/restock", json={
        "quantity": inventory_module.MAX_QUANTITY - 10,
    })
    assert response.status_code == 200
    assert response.json()["quantity"] == inventory_module.MAX_QUANTITY
    before_products = get_json(postgres_client, "/api/products")
    before_events = get_json(postgres_client, "/api/activity")
    assert postgres_client.post("/api/products/2/restock", json={"quantity": 1}).status_code == 409
    assert get_json(postgres_client, "/api/products") == before_products
    assert get_json(postgres_client, "/api/activity") == before_events


def test_postgres_eight_simultaneous_deliveries_are_atomic(postgres_client):
    barrier = Barrier(8)

    def receive_delivery(_):
        barrier.wait(timeout=20)
        return postgres_client.post("/api/products/2/restock", json={"quantity": 3})

    with ThreadPoolExecutor(max_workers=8) as workers:
        responses = list(workers.map(receive_delivery, range(8)))
    assert all(response.status_code == 200 for response in responses)
    assert sorted(response.json()["quantity"] for response in responses) == list(range(8, 30, 3))
    products = get_json(postgres_client, "/api/products")
    assert next(p for p in products if p["id"] == 2)["quantity"] == 29
    events = list(reversed([
        e for e in get_json(postgres_client, "/api/activity") if e["action"] == "restocked"
    ]))
    assert [(e["before"]["quantity"], e["after"]["quantity"]) for e in events] == [
        (quantity, quantity + 3) for quantity in range(5, 29, 3)
    ]
    assert all(e["product_id"] == 2 for e in events)
    assert get_json(postgres_client, "/api/summary")["total_units"] == 87


def test_postgres_failed_activity_insert_rolls_back_stock(postgres_client):
    before_products = get_json(postgres_client, "/api/products")
    before_events = get_json(postgres_client, "/api/activity")
    with postgres_client.app.state.engine.begin() as connection:
        # Force a real database write failure after the stock UPDATE succeeds.
        # This constraint exists only inside this test's disposable schema.
        connection.execute(text(
            "ALTER TABLE activity ADD CONSTRAINT reject_test_restock "
            "CHECK (action <> 'restocked')"
        ))
    with pytest.raises(IntegrityError):
        postgres_client.post("/api/products/2/restock", json={"quantity": 5})
    assert get_json(postgres_client, "/api/products") == before_products
    assert get_json(postgres_client, "/api/activity") == before_events


def test_postgres_zero_threshold_and_nonmutating_simulation(postgres_client):
    response = postgres_client.patch("/api/products/1", json={"quantity": 0, "min_threshold": 0})
    assert response.status_code == 200
    product = response.json()
    assert product["status"] == "SUFFICIENT STOCK"
    assert product["severity"] == "critical"
    assert product["restock_quantity"] == 0
    assert 1 not in [p["id"] for p in get_json(postgres_client, "/api/low-stock")]
    before_products = get_json(postgres_client, "/api/products")
    before_events = get_json(postgres_client, "/api/activity")
    before_summary = get_json(postgres_client, "/api/summary")
    response = postgres_client.post("/api/simulate", json={
        "sales": [{"product_id": 2, "quantity": 8}],
    })
    assert response.status_code == 200
    simulation = response.json()
    assert simulation["simulation"] is True
    assert simulation["total_remaining_units"] == 33
    projected = next(p for p in simulation["products"] if p["id"] == 2)
    assert projected["quantity"] == 5
    assert projected["projected_quantity"] == 0
    assert projected["projected_severity"] == "critical"
    assert projected["projected_restock_quantity"] == 10
    assert projected["unmet_demand"] == 3
    for payload, expected_status in [
        ({"sales": [{"product_id": 999, "quantity": 1}]}, 404),
        ({"sales": [{"product_id": 2, "quantity": 1}] * 2}, 422),
    ]:
        assert postgres_client.post("/api/simulate", json=payload).status_code == expected_status
    assert get_json(postgres_client, "/api/products") == before_products
    assert get_json(postgres_client, "/api/activity") == before_events
    assert get_json(postgres_client, "/api/summary") == before_summary


def test_postgres_restart_preserves_changes_and_deliberately_empty_inventory(postgres_url, inventory_module):
    with TestClient(inventory_module.create_app(postgres_url)) as first:
        assert first.post("/api/products/2/restock", json={"quantity": 5}).status_code == 200
        assert first.patch("/api/products/1", json={"price": "600.25"}).status_code == 200
        before_products = get_json(first, "/api/products")
        before_events = get_json(first, "/api/activity")
    with TestClient(inventory_module.create_app(postgres_url)) as restarted:
        assert get_json(restarted, "/api/products") == before_products
        assert get_json(restarted, "/api/activity") == before_events
        for product in before_products:
            assert restarted.delete(f"/api/products/{product['id']}").status_code == 204
        empty_events = get_json(restarted, "/api/activity")
    with TestClient(inventory_module.create_app(postgres_url)) as empty:
        assert get_json(empty, "/api/products") == []
        assert get_json(empty, "/api/low-stock") == []
        assert get_json(empty, "/api/summary") == {
            "total_products": 0, "total_units": 0, "low_stock_count": 0,
            "healthy_count": 0, "inventory_value": 0,
        }
        assert get_json(empty, "/api/activity") == empty_events
        assert len(empty_events) == len(before_events) + 5


def test_postgres_concurrent_initialization_seeds_exactly_once(postgres_url, inventory_module):
    from app.database import build_engine

    engines = [build_engine(postgres_url), build_engine(postgres_url)]
    barrier = Barrier(2)

    def initialize(engine):
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        barrier.wait(timeout=20)
        inventory_module.initialize_database(engine, factory)

    try:
        # The schema is empty here: neither a TestClient nor create_all has run.
        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(initialize, engines))
        with engines[0].connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM products")) == 5
            assert connection.scalar(text("SELECT sum(quantity) FROM products")) == 63
            assert connection.scalar(text("SELECT count(*) FROM activity WHERE action = 'seeded'")) == 5
            assert connection.scalar(text("SELECT count(*) FROM app_settings")) == 1
            assert connection.scalar(text("SELECT value FROM app_settings WHERE key = 'demo_seed_v1'")) == "complete"
        with TestClient(inventory_module.create_app(postgres_url)) as restarted:
            assert len(get_json(restarted, "/api/products")) == 5
            assert len(get_json(restarted, "/api/activity")) == 5
    finally:
        for engine in engines:
            engine.dispose()


def test_postgres_migration_preserves_data_and_deleted_id_high_water(postgres_url, inventory_module, tmp_path, monkeypatch):
    from app.migrate_sqlite import MigrationError, import_sqlite

    source = tmp_path / "migration-source.db"
    with monkeypatch.context() as environment:
        # This disposable source intentionally exercises the local SQLite mode,
        # including when the parity suite is launched from a cloud CI environment.
        environment.delenv("VERCEL", raising=False)
        source_app = inventory_module.create_app(f"sqlite:///{source.as_posix()}")
    with TestClient(source_app) as original:
        response = original.post("/api/products", json={
            "name": "Deleted high ID", "price": "123.45", "quantity": 3, "min_threshold": 4,
        })
        assert response.status_code == 201
        deleted_id = response.json()["id"]
        assert original.delete(f"/api/products/{deleted_id}").status_code == 204
        assert original.patch("/api/products/1", json={"price": "600.25", "quantity": 2}).status_code == 200
        with original.app.state.engine.begin() as connection:
            # Leave the activity sequence above its largest retained row as well.
            connection.execute(text("DELETE FROM activity WHERE id = (SELECT max(id) FROM activity)"))
            high_water = dict(connection.execute(text("SELECT name, seq FROM sqlite_sequence")).all())
            settings = connection.execute(text("SELECT key, value FROM app_settings ORDER BY key")).all()
        products = get_json(original, "/api/products")
        events = get_json(original, "/api/activity")
        summary = get_json(original, "/api/summary")
    assert high_water["products"] > max(p["id"] for p in products)
    assert high_water["activity"] > max(e["id"] for e in events)
    source_hash = sha256(source.read_bytes()).hexdigest()

    assert import_sqlite(source, postgres_url) == {
        "products": len(products), "activity": len(events), "app_settings": len(settings),
    }
    with TestClient(inventory_module.create_app(postgres_url)) as migrated:
        assert get_json(migrated, "/api/products") == products
        assert get_json(migrated, "/api/activity") == events
        assert get_json(migrated, "/api/summary") == summary
        with migrated.app.state.engine.connect() as connection:
            assert connection.execute(text("SELECT key, value FROM app_settings ORDER BY key")).all() == settings

        response = migrated.post("/api/products", json={
            "name": "After migration", "price": "9.99", "quantity": 1,
        })
        assert response.status_code == 201
        assert response.json()["id"] > high_water["products"]
        before_products = get_json(migrated, "/api/products")
        before_events = get_json(migrated, "/api/activity")
        assert before_events[0]["id"] > high_water["activity"]
        with pytest.raises(MigrationError, match="Target database is not empty"):
            import_sqlite(source, postgres_url)
        assert get_json(migrated, "/api/products") == before_products
        assert get_json(migrated, "/api/activity") == before_events
    assert sha256(source.read_bytes()).hexdigest() == source_hash


def test_postgres_migration_failure_rolls_back_new_schema_and_rows(postgres_url, inventory_module, tmp_path, monkeypatch):
    from sqlalchemy import inspect
    from app.database import build_engine
    from app.migrate_sqlite import import_sqlite

    source = tmp_path / "rollback-source.db"
    with monkeypatch.context() as environment:
        environment.delenv("VERCEL", raising=False)
        source_app = inventory_module.create_app(f"sqlite:///{source.as_posix()}")
    with TestClient(source_app):
        pass

    def reject_sequence_restore(*args, **kwargs):
        raise RuntimeError("test failure after row copy")

    monkeypatch.setattr("app.migrate_sqlite.restore_sequence_high_water", reject_sequence_restore)
    with pytest.raises(RuntimeError, match="test failure after row copy"):
        import_sqlite(source, postgres_url)
    engine = build_engine(postgres_url)
    try:
        with engine.connect() as connection:
            assert inspect(connection).get_table_names() == []
    finally:
        engine.dispose()


def test_postgres_migration_refuses_unrelated_materialized_view(postgres_url, inventory_module, tmp_path, monkeypatch):
    from app.database import build_engine
    from app.migrate_sqlite import MigrationError, import_sqlite

    source = tmp_path / "view-source.db"
    with monkeypatch.context() as environment:
        environment.delenv("VERCEL", raising=False)
        source_app = inventory_module.create_app(f"sqlite:///{source.as_posix()}")
    with TestClient(source_app):
        pass
    engine = build_engine(postgres_url)
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE MATERIALIZED VIEW existing_report AS SELECT 42 AS saved_value"))
        with pytest.raises(MigrationError, match="unrelated tables or views"):
            import_sqlite(source, postgres_url)
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT saved_value FROM existing_report")) == 42
            assert connection.scalar(text("SELECT count(*) FROM information_schema.tables WHERE table_schema = current_schema()")) == 0
    finally:
        engine.dispose()
