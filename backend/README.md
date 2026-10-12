# Smart Store Optimizer — Python API

FastAPI + SQLAlchemy inventory service with SQLite locally and persistent PostgreSQL in the cloud. The frontend reads and changes this database through HTTP; the stock rule is implemented in Python. Both database modes use the same API and business rules.

## Run

Python 3.12 is pinned in `.python-version`. From this directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On macOS/Linux, use `.venv/bin/python` instead of `.venv\Scripts\python.exe`.

If the environment does not include pip, `uv pip install --python .venv/Scripts/python.exe -r requirements-lock.txt` installs into the same Windows virtual environment.

Interactive API documentation: http://127.0.0.1:8000/docs

## Persistence and configuration

- Default database: `backend/data/inventory.db`, resolved relative to the source file, independent of the working directory.
- Five requested demo products are inserted only on the first startup, using a persistent seed marker. Restarting preserves edits, removals, activity, and even a deliberately empty inventory.
- Optional `DATABASE_URL=sqlite:///absolute/path/inventory.db` selects another local database. Its parent directory must exist. `DATABASE_URL=postgresql://...` selects PostgreSQL; `postgres://...` and `postgresql+psycopg://...` are also accepted and use Psycopg 3.
- On Vercel, `DATABASE_URL` must point to PostgreSQL. Missing configuration or a SQLite URL fails immediately instead of silently writing to temporary server storage.
- Optional `CORS_ORIGINS` is a comma separated list; defaults allow `http://localhost:3000` and `http://127.0.0.1:3000`.
- Prices are rupee amounts at the API boundary and integer paise in either database. The allowed range is ₹0–₹10,000,000, with at most two decimal places. Stock and thresholds are integers from 0 to 1,000,000.
- This university demo has no application authentication. Use hosting access protection before sharing a deployment containing real inventory.

## PostgreSQL and cloud startup

Use a managed PostgreSQL transaction-pooler connection string for the runtime `DATABASE_URL`. The engine uses `NullPool` so each serverless instance does not hold its own idle connection pool, a 10-second connection timeout, and disabled automatic prepared statements for pooler compatibility. TLS defaults to `sslmode=require`; an explicit provider `sslmode` is preserved. Keep connection strings in environment secrets, never in source control.

Each startup takes a PostgreSQL transaction-level advisory lock before schema creation and seed checks. The lock, schema operations, initial products, activity, and seed marker share one connection and transaction. A 30-second lock timeout bounds startup contention. This makes concurrent cold starts seed exactly once and preserves intentionally empty inventory. SQLite retains its local configuration.

See [`../DEPLOYMENT.md`](../DEPLOYMENT.md) for the frontend and FastAPI service configuration. If retaining saved local inventory, complete the import below **before the first cloud startup**. Otherwise the first startup seeds the demo products, and the importer correctly refuses that nonempty target.

## One-time import of saved local inventory

Pause writes to the local application while taking the final snapshot and importing. The source database is opened read-only; the tool does not modify or delete it. Start with a preview:

```powershell
.\.venv\Scripts\python.exe -m app.migrate_sqlite --source data/inventory.db
```

The preview reports row counts and the previous highest allocated IDs. It never contacts the target. To apply, set `MIGRATION_DATABASE_URL` securely to a **direct** PostgreSQL URL for the empty target, then run:

```powershell
.\.venv\Scripts\python.exe -m app.migrate_sqlite --source data/inventory.db --apply --target-env MIGRATION_DATABASE_URL
```

The importer checks the source integrity and recognized schema, requires its persistent seed marker, and rejects unrelated tables or any existing target data. It preserves every product, all activity (including deleted-product history), JSON snapshots, custom settings, and the seed marker. It also preserves SQLite sequence high-water values so deleted IDs are not reused. All target writes and sequence restarts are transactional; failures roll back the import. Re-running against an imported or seeded target is refused without overwriting it. Do not clear a nonempty database just to make an import succeed.

After a successful import, start the API using its runtime `DATABASE_URL` and compare `/api/products`, `/api/summary`, and `/api/activity` with the local source. The importer prints counts and errors without printing connection secrets. `--target-env` accepts an environment-variable name; the default is `DATABASE_URL`.

## HTTP API

| Method | Route | Behavior |
|---|---|---|
| GET | `/api/health` | Service and database health |
| GET | `/api/products` | Product list with computed status, severity, restock suggestion, and value |
| POST | `/api/products` | Create product; `name`, `price`, `quantity`, optional `min_threshold` (default 10) |
| PATCH | `/api/products/{id}` | Update one or more product fields |
| POST | `/api/products/{id}/restock` | Add a received delivery to stock atomically; body `{"quantity": 5}` |
| DELETE | `/api/products/{id}` | Delete product, preserving audit history |
| GET | `/api/low-stock` | Products with `quantity < min_threshold` |
| GET | `/api/summary` | Counts, total units, and inventory value |
| GET | `/api/activity` | Most recent persisted events; optional `limit` 1–200 |
| POST | `/api/simulate` | Read-only hypothetical sales projection |

The exact stock rule is:

```python
def detect_low_stock(quantity: int, min_threshold: int) -> StockStatus:
    return "LOW STOCK" if quantity < min_threshold else "SUFFICIENT STOCK"
```

`restock_quantity = max(0, min_threshold - quantity)` restores stock to its threshold. Zero units are marked critical; other low stock is warning. Stockout severity is independent of the low-stock rule: zero quantity with a zero threshold is sufficient by the threshold rule but still has critical stockout severity. Equality to the threshold is sufficient. All product changes and associated activity are committed together. Deleted IDs are never reused.

Restock accepts a strictly positive integer `quantity` from 1 to 1,000,000 and returns the updated product. It rejects unknown products with 404, invalid quantities or unexpected fields with 422, and any delivery that would put stock above 1,000,000 with 409. The quantity is incremented by a guarded database statement, so concurrent restocks preserve every delivery. A `restocked` activity entry containing the exact before/after snapshots is committed in the same transaction; failed requests leave both stock and history unchanged. Repeated successful requests represent separate deliveries.

Simulation request:

```json
{"sales": [{"product_id": 1, "quantity": 20}]}
```

The response includes all products, their unchanged actual fields, and `projected_quantity`, `projected_status`, `projected_restock_quantity`, `projected_severity`, `sales_quantity`, and `unmet_demand`. Sales beyond available stock clamp the projected quantity to zero and report unmet demand. Duplicate or unknown product IDs are rejected. Simulation never writes inventory or activity. It is deterministic scenario analysis, not an AI prediction.

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use temporary databases and cover below/equal/above threshold, zero stock, seed values, CRUD, exact money storage, validation, activity, summary changes, restart persistence, deleting all products without reseeding, CORS, and simulations without mutation. Restock tests also verify concurrent deliveries, maximum stock, atomic rollback, updated alerts and metrics, and restart persistence.

Configuration and migration tests additionally verify cloud fail-fast behavior, URL escaping, TLS/pooler options, seed rollback, read-only snapshots, settings/JSON round trips, nonempty-target guards, and deleted-ID high-water preservation. These local tests do not require a running PostgreSQL database.

The opt-in PostgreSQL suite exercises the real driver, CRUD, exact money, alerts, simulation, eight concurrent restocks, database-triggered rollback, concurrent initialization, restart persistence, empty inventory, and the SQLite import. Set `TEST_POSTGRES_URL` to a **direct disposable PostgreSQL database** whose role can create schemas, then run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_postgres_parity.py -q
```

Each test creates a uniquely named schema, verifies its search path, and drops only that schema afterward. It never falls back to `DATABASE_URL`. With no `TEST_POSTGRES_URL`, these tests are skipped; a passing SQLite suite alone is not proof of PostgreSQL parity. For a local PostgreSQL CI service without TLS, explicitly append `?sslmode=disable` to its test URL.

The current Windows workspace can run all local tests, but its Application Control policy blocks the Psycopg binary DLL. Run real PostgreSQL tests and the one-time import on a supported environment that permits the native driver, such as Linux CI or a trusted administration environment; do not bypass that policy.

Direct dependencies are pinned in `requirements.txt`; `requirements-lock.txt` also pins the full tested dependency set. The tested Starlette version emits a non-failing deprecation warning about its HTTPX test client; all behavior checks still execute.
