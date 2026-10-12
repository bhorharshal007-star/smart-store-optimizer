"""Configuration and migration-safety checks that never contact PostgreSQL."""

from hashlib import sha256
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

from app.database import build_engine, normalize_database_url, resolve_database_url
from app.main import Base, create_app, initialize_database
from app.migrate_sqlite import (
    MigrationError, copy_snapshot_rows, ensure_empty_target, import_sqlite,
    main as migration_main, read_sqlite_snapshot,
)


@pytest.fixture(autouse=True)
def local_test_environment(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_postgresql_aliases_preserve_escaped_credentials_and_provider_options(scheme):
    url = normalize_database_url(
        f"{scheme}://store:p%40ss%3Aword%2F%25@db.invalid:5432/inventory?sslmode=verify-full&application_name=smart-store"
    )
    assert url.drivername == "postgresql+psycopg"
    assert url.password == "p@ss:word/%"
    assert url.database == "inventory"
    assert url.query == {"sslmode": "verify-full", "application_name": "smart-store"}


@pytest.mark.parametrize("value", [None, "", "   "])
def test_vercel_requires_database_configuration(monkeypatch, value):
    monkeypatch.setenv("VERCEL", "1")
    if value is not None:
        monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        resolve_database_url()


def test_vercel_rejects_ephemeral_sqlite_but_accepts_postgresql(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(RuntimeError, match="persistent PostgreSQL"):
        build_engine("sqlite:///:memory:")
    monkeypatch.setenv("DATABASE_URL", "postgres://store:private@db.invalid/inventory")
    assert resolve_database_url().drivername == "postgresql+psycopg"


def test_explicit_local_database_overrides_environment_and_keeps_sqlite_working(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://store:private@db.invalid/inventory")
    engine = build_engine("sqlite:///:memory:")
    assert isinstance(engine.pool, StaticPool)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE local_check (value INTEGER)")
            connection.exec_driver_sql("INSERT INTO local_check VALUES (42)")
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT value FROM local_check").scalar() == 42
    finally:
        engine.dispose()


@pytest.mark.parametrize("sslmode", [None, "verify-full", "disable"])
def test_postgresql_engine_uses_pooler_safe_settings_without_loading_native_driver(monkeypatch, sslmode):
    # Test the configuration boundary without importing a native driver or opening
    # a socket. The opt-in PostgreSQL suite exercises the actual driver/connection.
    captured = {}
    sentinel = object()

    def capture_engine(url, **options):
        captured.update(url=url, **options)
        return sentinel

    monkeypatch.setattr("app.database.create_engine", capture_engine)
    query = f"?sslmode={sslmode}" if sslmode else ""
    assert build_engine(f"postgres://store:private@db.invalid/inventory{query}") is sentinel
    assert captured["url"].drivername == "postgresql+psycopg"
    assert captured["poolclass"] is NullPool
    assert captured["hide_parameters"] is True
    assert captured["connect_args"]["connect_timeout"] == 10
    assert captured["connect_args"]["prepare_threshold"] is None
    if sslmode:
        assert captured["url"].query["sslmode"] == sslmode
        assert "sslmode" not in captured["connect_args"]
    else:
        assert captured["connect_args"]["sslmode"] == "require"


def test_invalid_connection_strings_do_not_echo_credentials():
    for value in ("postgres://user:secret-password@host:notaport/store", "mysql://user:secret-password@host/store"):
        with pytest.raises(ValueError) as error:
            normalize_database_url(value)
        assert "secret-password" not in str(error.value)


def test_seed_failure_rolls_back_products_history_and_marker(tmp_path, monkeypatch):
    engine = build_engine(f"sqlite:///{(tmp_path / 'seed.db').as_posix()}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def fail_history(*args, **kwargs):
        raise RuntimeError("activity write failed")

    try:
        with monkeypatch.context() as patch:
            patch.setattr("app.main.record_activity", fail_history)
            with pytest.raises(RuntimeError, match="activity write failed"):
                initialize_database(engine, factory)
        # Startup can be retried, and the failed attempt left no partial seed.
        initialize_database(engine, factory)
        with engine.connect() as connection:
            assert len(connection.execute(select(Base.metadata.tables["products"])).all()) == 5
            assert len(connection.execute(select(Base.metadata.tables["activity"])).all()) == 5
            assert len(connection.execute(select(Base.metadata.tables["app_settings"])).all()) == 1
    finally:
        engine.dispose()


@pytest.fixture
def saved_sqlite(tmp_path):
    path = tmp_path / "saved.db"
    with TestClient(create_app(f"sqlite:///{path.as_posix()}")) as client:
        product = client.post("/api/products", json={
            "name": "Temporary high ID", "price": 12.34, "quantity": 2,
        }).json()
        client.delete(f"/api/products/{product['id']}")
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO app_settings (key, value) VALUES ('custom_setting', 'preserve me')")
        db.execute("DELETE FROM activity WHERE id=(SELECT max(id) FROM activity)")
    return path


def test_read_only_snapshot_keeps_json_settings_and_deleted_id_high_water(saved_sqlite):
    before = sha256(saved_sqlite.read_bytes()).hexdigest()
    snapshot = read_sqlite_snapshot(saved_sqlite)
    assert snapshot.counts == {"products": 5, "activity": 6, "app_settings": 2}
    assert snapshot.high_water == {"products": 6, "activity": 7}
    assert snapshot.tables["activity"][-1]["after"]["price"] == 12.34
    assert {row["key"]: row["value"] for row in snapshot.tables["app_settings"]} == {
        "custom_setting": "preserve me", "demo_seed_v1": "complete",
    }
    assert sha256(saved_sqlite.read_bytes()).hexdigest() == before


def test_missing_source_is_not_created(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(MigrationError, match="existing SQLite"):
        read_sqlite_snapshot(path)
    assert not path.exists()


@pytest.mark.parametrize("problem", ["missing_marker", "extra_table", "invalid_json"])
def test_unrecognized_or_incomplete_source_is_refused(saved_sqlite, problem):
    with sqlite3.connect(saved_sqlite) as db:
        if problem == "missing_marker":
            db.execute("DELETE FROM app_settings WHERE key='demo_seed_v1'")
        elif problem == "extra_table":
            db.execute("CREATE TABLE unrelated_private_data (value TEXT)")
        else:
            db.execute("UPDATE activity SET after='not-json' WHERE id=1")
    with pytest.raises(MigrationError):
        read_sqlite_snapshot(saved_sqlite)


def test_snapshot_rows_round_trip_without_losing_json_or_custom_settings(saved_sqlite, tmp_path):
    snapshot = read_sqlite_snapshot(saved_sqlite)
    engine = build_engine(f"sqlite:///{(tmp_path / 'copy.db').as_posix()}")
    try:
        with engine.begin() as connection:
            ensure_empty_target(connection)
            Base.metadata.create_all(connection)
            copy_snapshot_rows(connection, snapshot)
        with engine.connect() as connection:
            for name, expected in snapshot.tables.items():
                table = Base.metadata.tables[name]
                key = table.c.key if name == "app_settings" else table.c.id
                actual = [dict(row) for row in connection.execute(select(table).order_by(key)).mappings()]
                assert actual == expected
            with pytest.raises(MigrationError, match="Target database is not empty"):
                ensure_empty_target(connection)
    finally:
        engine.dispose()


def test_target_guards_refuse_unrelated_tables_and_sqlite_import(saved_sqlite):
    with pytest.raises(MigrationError, match="must be PostgreSQL"):
        import_sqlite(saved_sqlite, "sqlite:///:memory:")
    engine = build_engine("sqlite:///:memory:")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE unrelated (value INTEGER)")
            with pytest.raises(MigrationError, match="unrelated tables"):
                ensure_empty_target(connection)
    finally:
        engine.dispose()


def test_cli_defaults_to_read_only_preview_and_requires_explicit_target(saved_sqlite, capsys):
    assert migration_main(["--source", str(saved_sqlite)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["target_contacted"] is False
    assert result["source_modified"] is False
    assert result["preview"]["products"] == 5
    assert migration_main(["--source", str(saved_sqlite), "--apply"]) == 2
    assert "Set the DATABASE_URL" in capsys.readouterr().err
