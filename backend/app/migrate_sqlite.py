"""One-time, non-overwriting import of saved SQLite inventory into PostgreSQL.

Preview: python -m app.migrate_sqlite --source data/inventory.db
Import:  python -m app.migrate_sqlite --source data/inventory.db --apply
The target URL is read from DATABASE_URL (or the name passed to --target-env).
"""

import argparse
from contextlib import closing
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
import sys

from sqlalchemy import JSON, inspect, select, text
from sqlalchemy.engine import Connection, URL
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.database import INITIALIZATION_LOCK, build_engine, initialization_transaction, normalize_database_url
from app.models import Base


class MigrationError(ValueError):
    """An input or target failed a safety check; nothing should be overwritten."""


@dataclass(frozen=True)
class Snapshot:
    tables: dict[str, list[dict]]
    high_water: dict[str, int]

    @property
    def counts(self) -> dict[str, int]:
        return {name: len(rows) for name, rows in self.tables.items()}


TABLE_NAMES = ("products", "activity", "app_settings")


def read_sqlite_snapshot(source: Path) -> Snapshot:
    """Read one consistent SQLite transaction without opening a writable handle."""
    source = Path(source).resolve()
    if not source.is_file():
        raise MigrationError("Source must be an existing SQLite database file")
    tables: dict[str, list[dict]] = {}
    high_water: dict[str, int] = {}
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only = ON")
            db.execute("BEGIN")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise MigrationError("Source database failed the SQLite integrity check")
            existing = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )}
            if existing != set(TABLE_NAMES):
                raise MigrationError("Source schema does not match this inventory app; expected products, activity and app_settings")
            for name in TABLE_NAMES:
                # Identifiers are application constants, never CLI/user strings.
                columns = {row[1] for row in db.execute(f'PRAGMA table_info("{name}")')}
                expected = set(Base.metadata.tables[name].columns.keys())
                if columns != expected:
                    raise MigrationError(f"Source {name} columns do not match this app version")
                key = "key" if name == "app_settings" else "id"
                rows = [dict(row) for row in db.execute(f'SELECT * FROM "{name}" ORDER BY "{key}"')]
                if name == "activity":
                    for row in rows:
                        for field in ("before", "after"):
                            value = row[field]
                            row[field] = json.loads(value) if value is not None else None
                            if row[field] is not None and not isinstance(row[field], dict):
                                raise MigrationError("Source activity snapshots must be JSON objects or null")
                tables[name] = rows
            if not any(row["key"] == "demo_seed_v1" for row in tables["app_settings"]):
                raise MigrationError("Source has no demo_seed_v1 marker; refusing an import that could reseed existing inventory")
            sequences = {row[0]: row[1] for row in db.execute("SELECT name, seq FROM sqlite_sequence")}
            for name in ("products", "activity"):
                high_water[name] = max([0, sequences.get(name, 0)] + [row["id"] for row in tables[name]])
                if high_water[name] >= 2_147_483_647:
                    raise MigrationError("Source IDs exceed the supported PostgreSQL integer sequence range")
    except (sqlite3.Error, json.JSONDecodeError, TypeError) as error:
        raise MigrationError("Source database cannot be read as a valid inventory snapshot") from error
    return Snapshot(tables=tables, high_water=high_water)


def ensure_empty_target(connection: Connection) -> None:
    """Reject existing app data and unrelated tables in the destination schema."""
    inspector = inspect(connection)
    existing = set(inspector.get_table_names())
    views = inspector.get_view_names()
    if connection.dialect.name == "postgresql":
        views += inspector.get_materialized_view_names()
    if existing - set(TABLE_NAMES) or views:
        raise MigrationError("Target schema contains unrelated tables or views; use an empty destination schema")
    for name in TABLE_NAMES:
        if name in existing:
            columns = {column["name"] for column in inspector.get_columns(name)}
            if columns != set(Base.metadata.tables[name].columns.keys()):
                raise MigrationError("Target schema does not match this app; use an empty destination schema")
            if connection.execute(select(Base.metadata.tables[name]).limit(1)).first() is not None:
                raise MigrationError("Target database is not empty; no existing inventory or history was changed")


def copy_snapshot_rows(connection: Connection, snapshot: Snapshot) -> None:
    """Copy explicit IDs and typed JSON; caller owns the transaction and guards."""
    for name in TABLE_NAMES:
        rows = snapshot.tables[name]
        if rows:
            connection.execute(Base.metadata.tables[name].insert(), rows)


def export_snapshot(snapshot: Snapshot) -> dict:
    """Transport data and authoritative PostgreSQL DDL to the optional JS importer.

    Compilation uses the PostgreSQL dialect without importing a native driver.
    The CLI's explicit --export-json mode is intended for a subprocess pipe, not
    logs or source control: unlike the default preview, it contains inventory data.
    """
    dialect = postgresql.dialect()
    schema = {}
    for name in TABLE_NAMES:
        table = Base.metadata.tables[name]
        schema[name] = {
            "columns": list(table.columns.keys()),
            "json_columns": [column.name for column in table.columns
                             if isinstance(column.type, JSON)],
            "create_sql": str(CreateTable(table).compile(dialect=dialect)),
            "index_sql": [str(CreateIndex(index).compile(dialect=dialect))
                          for index in sorted(table.indexes, key=lambda item: item.name)],
        }
    return {"version": 1, "initialization_lock": INITIALIZATION_LOCK,
            "tables": snapshot.tables, "counts": snapshot.counts,
            "high_water": snapshot.high_water, "schema": schema}


def restore_sequence_high_water(connection: Connection, snapshot: Snapshot) -> None:
    for name in ("products", "activity"):
        sequence = connection.scalar(text("SELECT pg_get_serial_sequence(:table, 'id')"), {"table": name})
        if not sequence:
            raise MigrationError(f"Target {name} table has no generated ID sequence")
        preparer = connection.dialect.identifier_preparer
        qualified = ".".join(preparer.quote(identifier) for identifier in preparer.unformat_identifiers(sequence))
        next_id = snapshot.high_water[name] + 1
        # RESTART is transactional (unlike setval), so a later failure rolls back
        # both the data import and sequence changes. IDs are validated integers.
        connection.exec_driver_sql(f"ALTER SEQUENCE {qualified} RESTART WITH {next_id}")


def import_sqlite(source: Path, target_url: str | URL) -> dict[str, int]:
    snapshot = read_sqlite_snapshot(source)
    target = normalize_database_url(target_url)
    if target.get_backend_name() != "postgresql":
        raise MigrationError("Import target must be PostgreSQL; the source SQLite database is never modified")
    engine = build_engine(target)
    try:
        with initialization_transaction(engine) as connection:
            ensure_empty_target(connection)
            Base.metadata.create_all(connection)
            # Cooperate with startup's advisory lock and also block any ordinary
            # app writes until the final emptiness check and import have committed.
            connection.exec_driver_sql("LOCK TABLE products, activity, app_settings IN ACCESS EXCLUSIVE MODE")
            ensure_empty_target(connection)
            copy_snapshot_rows(connection, snapshot)
            restore_sequence_high_water(connection, snapshot)
        return snapshot.counts
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="Existing SQLite inventory database")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--apply", action="store_true", help="Import into an empty PostgreSQL target (default is read-only preview)")
    modes.add_argument("--export-json", action="store_true", help="Write a sensitive data/DDL payload to stdout for the optional Node importer; never contacts PostgreSQL")
    parser.add_argument("--target-env", default="DATABASE_URL", help="Environment variable holding the PostgreSQL URL; never put credentials on the command line")
    args = parser.parse_args(argv)
    try:
        if args.apply:
            target = os.getenv(args.target_env)
            if not target:
                raise MigrationError(f"Set the {args.target_env} environment variable before applying the import")
            counts = import_sqlite(args.source, target)
            print(json.dumps({"imported": counts, "source_modified": False}))
        elif args.export_json:
            print(json.dumps(export_snapshot(read_sqlite_snapshot(args.source)), ensure_ascii=True))
        else:
            snapshot = read_sqlite_snapshot(args.source)
            print(json.dumps({"preview": snapshot.counts, "id_high_water": snapshot.high_water,
                              "target_contacted": False, "source_modified": False}))
        return 0
    except (MigrationError, ValueError) as error:
        print(f"Import refused: {error}", file=sys.stderr)
        return 2
    except SQLAlchemyError as error:
        # Database exceptions may contain connection details; report only the type.
        print(f"Import failed ({type(error).__name__}); check connectivity, database permissions and schema compatibility. Verify the target before retrying after a connection failure.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
