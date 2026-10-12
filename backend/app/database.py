"""Database configuration shared by the API and one-time data import tooling."""

from contextlib import contextmanager
import os
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.pool import NullPool, StaticPool


# All app instances and the importer use this transaction-scoped lock. It also
# protects create_all(), whose table-existence check alone is not concurrency safe.
INITIALIZATION_LOCK = 1_905_202_610


def normalize_database_url(value: str | URL) -> URL:
    """Select Psycopg 3 while preserving escaped credentials and URL options."""
    try:
        url = make_url(value)
    except (ArgumentError, ValueError, TypeError):
        # Never echo a connection string: it can contain a password.
        raise ValueError("DATABASE_URL must be a valid SQLite or PostgreSQL URL") from None
    if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"}:
        return url.set(drivername="postgresql+psycopg")
    if url.drivername not in {"sqlite", "sqlite+pysqlite"}:
        raise ValueError("Use a SQLite URL or PostgreSQL with the psycopg driver")
    return url


def resolve_database_url(database_url: str | URL | None = None) -> URL:
    value = database_url if database_url is not None else os.getenv("DATABASE_URL")
    if isinstance(value, str):
        value = value.strip()
    on_vercel = os.getenv("VERCEL") == "1"
    if not value:
        if on_vercel:
            raise RuntimeError("DATABASE_URL is required on Vercel; configure persistent PostgreSQL storage")
        default_db = Path(__file__).resolve().parents[1] / "data" / "inventory.db"
        default_db.parent.mkdir(parents=True, exist_ok=True)
        return URL.create("sqlite", database=default_db.as_posix())
    url = normalize_database_url(value)
    if on_vercel and url.get_backend_name() != "postgresql":
        raise RuntimeError("Vercel requires a persistent PostgreSQL DATABASE_URL; local SQLite is only for local use")
    return url


def build_engine(database_url: str | URL | None = None) -> Engine:
    url = resolve_database_url(database_url)
    if url.get_backend_name() == "sqlite":
        options = {"connect_args": {"check_same_thread": False, "timeout": 15}}
        if url.database in (None, "", ":memory:"):
            options["poolclass"] = StaticPool
        return create_engine(url, **options)
    # Use a managed transaction-pooler URL for the cloud. Returning every session's
    # connection avoids retaining a separate idle pool in every function instance.
    # Disabling automatic preparation is compatible with transaction poolers.
    connect_args = {"connect_timeout": 10, "prepare_threshold": None}
    if not url.query.get("sslmode"):
        connect_args["sslmode"] = "require"
    return create_engine(url, poolclass=NullPool, connect_args=connect_args,
                         hide_parameters=True)


def build_snapshot_engine(path: Path) -> Engine:
    """Open a request-local working copy; its private Blob remains durable storage."""
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError("Snapshot working database must already exist")
    return create_engine(URL.create("sqlite", database=path.as_posix()),
                         connect_args={"check_same_thread": False, "timeout": 15},
                         poolclass=NullPool)


@contextmanager
def initialization_transaction(engine: Engine):
    """Serialize cloud schema/seed/import work on the transaction's connection."""
    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text("SET LOCAL lock_timeout = '30s'"))
            connection.execute(text("SELECT pg_advisory_xact_lock(:key)"),
                               {"key": INITIALIZATION_LOCK})
        yield connection
