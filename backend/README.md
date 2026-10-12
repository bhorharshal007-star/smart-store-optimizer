# Smart Store Optimizer — Python API

FastAPI + SQLAlchemy inventory service with SQLite locally and a durable private Vercel Blob snapshot in the current cloud deployment. The frontend reads and changes inventory through the same HTTP routes and Python stock rules in both modes. PostgreSQL is an optional advanced alternative, not a deployment requirement. Public demo: [smart-store-optimizer.vercel.app](https://smart-store-optimizer.vercel.app).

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

- Local default database: `backend/data/inventory.db`, resolved relative to the source file, independent of the working directory.
- In local database mode, five requested demo products are inserted only on the first startup, using a persistent seed marker. Restarting preserves edits, removals, activity, and even a deliberately empty inventory.
- Optional `DATABASE_URL=sqlite:///absolute/path/inventory.db` selects another local database. Its parent directory must exist. `DATABASE_URL=postgresql://...` selects PostgreSQL; `postgres://...` and `postgresql+psycopg://...` are also accepted and use Psycopg 3.
- The Vercel demo selects `INVENTORY_STORAGE=vercel_blob` and uses `BLOB_READ_WRITE_TOKEN`, `BLOB_STORE_ID`, and optional `BLOB_PATHNAME` (default `inventory/smart-store.sqlite3`). `DATABASE_URL` is not required in this mode. Outside Blob mode, Vercel requires a persistent PostgreSQL URL and rejects ephemeral SQLite configuration.
- Optional `CORS_ORIGINS` is a comma separated list; defaults allow `http://localhost:3000` and `http://127.0.0.1:3000`.
- Prices are rupee amounts at the API boundary and integer paise in either database. The allowed range is ₹0–₹10,000,000, with at most two decimal places. Stock and thresholds are integers from 0 to 1,000,000.
- This is a public shared university demo: every visitor can perform inventory CRUD and restock actions. Application authentication and authorization are future work. Preview deployments are not configured yet; use separate storage and protection if adding them.

## Private Vercel Blob snapshots

Set `INVENTORY_STORAGE=vercel_blob` to use the connected private store. `BLOB_READ_WRITE_TOKEN` is a server-only secret; `BLOB_STORE_ID` accepts its optional `store_` prefix. `BLOB_PATHNAME` defaults to `inventory/smart-store.sqlite3`. The adapter constructs a private HTTPS Blob URL and never exposes its credential to the browser.

Initialize the private object with a consistent SQLite backup before serving requests. The original snapshot preserves products, all activity, settings, the seed marker, and SQLite sequence high-water values. An absent, corrupt, or incompatible snapshot fails closed with `503`; it is not silently replaced with sample data. The source local database remains separate and is not synchronized after the transfer.

Each inventory request downloads the complete current object using an uncached read and receives its matching ETag. A temporary SQLite copy runs the existing models and routes. A changed snapshot is uploaded with an ETag precondition, and the successful API response is withheld until the save is confirmed. Confirmed conflicts replay the request against fresh data for at most eight attempts, then return `409`. Other storage failures return `503` without automatically replaying an uncertain write. After an uncertain failure, reload before repeating an action: the server might have saved it before the response was lost. Reads and simulation do not save unchanged snapshots.

Snapshot size is limited to **16 MiB**. Downloading the whole database per request and uploading it per change is suitable for a small shared demo, not high-volume inventory traffic. Activity growth increases snapshot size, and simultaneous writers contend on one object. Keep backups and move to a database service if scale requires it. See [deployment setup](../DEPLOYMENT.md) for environment configuration and verification.

## Optional advanced PostgreSQL mode


For this optional mode, unset `INVENTORY_STORAGE=vercel_blob` and use a managed PostgreSQL transaction-pooler connection string for the runtime `DATABASE_URL`. The engine uses `NullPool` so each serverless instance does not hold its own idle connection pool, a 10-second connection timeout, and disabled automatic prepared statements for pooler compatibility. TLS defaults to `sslmode=require`; an explicit provider `sslmode` is preserved. Keep connection strings in environment secrets, never in source control.

Each startup takes a PostgreSQL transaction-level advisory lock before schema creation and seed checks. The lock, schema operations, initial products, activity, and seed marker share one connection and transaction. A 30-second lock timeout bounds startup contention. This makes concurrent cold starts seed exactly once and preserves intentionally empty inventory. SQLite retains its local configuration.

See [`../DEPLOYMENT.md`](../DEPLOYMENT.md) for the frontend and FastAPI service configuration. If retaining saved local inventory, complete the import below **before the first PostgreSQL-mode startup**. Otherwise the first startup seeds the demo products, and the importer correctly refuses that nonempty target.

## Optional SQLite-to-PostgreSQL import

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

Restock accepts a strictly positive integer `quantity` from 1 to 1,000,000 and returns the updated product. It rejects unknown products with 404, invalid quantities or unexpected fields with 422, and any delivery that would put stock above 1,000,000 with 409. The quantity is incremented by a guarded database statement, so concurrent restocks preserve every delivery. A `restocked` activity entry containing the exact before/after snapshots is committed in the same transaction; validation and database-transaction failures leave both stock and history unchanged. Blob transport failures can have an uncertain save outcome as described above. Repeated successful requests represent separate deliveries.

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

Private Blob tests cover uncached transport, exact version checks, bounded conflict replay, persistence across requests, storage failures, corrupt snapshots, and unchanged simulations without contacting live storage. Configuration and migration tests additionally verify cloud fail-fast behavior, URL escaping, TLS/pooler options, seed rollback, read-only snapshots, settings/JSON round trips, nonempty-target guards, and deleted-ID high-water preservation. These local tests do not require a running PostgreSQL database.

The opt-in PostgreSQL suite exercises the real driver, CRUD, exact money, alerts, simulation, eight concurrent restocks, database-triggered rollback, concurrent initialization, restart persistence, empty inventory, and the SQLite import. Set `TEST_POSTGRES_URL` to a **direct disposable PostgreSQL database** whose role can create schemas, then run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_postgres_parity.py -q
```

Each test creates a uniquely named schema, verifies its search path, and drops only that schema afterward. It never falls back to `DATABASE_URL`. With no `TEST_POSTGRES_URL`, these tests are skipped; a passing SQLite suite alone is not proof of PostgreSQL parity. For a local PostgreSQL CI service without TLS, explicitly append `?sslmode=disable` to its test URL.

The current Windows workspace can run all local tests, but its Application Control policy blocks the Psycopg binary DLL. Run Python PostgreSQL parity checks on a supported environment such as Linux CI. The optional pure-JavaScript transport below supports PostgreSQL migration from this Windows workspace without changing that policy. It is not used by the Vercel Blob deployment.

### Optional pure-JavaScript migration transport

The helper under `scripts/` is an administration tool, not an application dependency. It starts the Python read-only snapshot exporter as a subprocess and keeps its inventory/DDL payload in memory. PostgreSQL schema definitions and constraints are compiled from the same SQLAlchemy models; the helper uses one `pg` client and one transaction for the advisory lock, emptiness guards, writes, and sequence restarts. The saved database and its credentials are not uploaded to GitHub.

From `backend/`:

```powershell
npm.cmd ci --prefix scripts --ignore-scripts --no-fund --no-audit
node scripts/migrate-sqlite.mjs --source data/inventory.db
node scripts/migrate-sqlite.mjs --source data/inventory.db --apply --target-env MIGRATION_DATABASE_URL
```

Set the direct target secret in `MIGRATION_DATABASE_URL` before the apply command. The helper locates the local `.venv` by default; use `--python /path/to/python` or `PYTHON_EXECUTABLE` to select another interpreter with the backend dependencies installed. Preview does not load `pg` or contact the target. Apply requires an empty target and must run before cloud startup, just like the Python importer. Omitted TLS mode defaults to certificate verification; explicit provider TLS options are retained.

Run `npm.cmd test --prefix scripts` for helper checks. Its real PostgreSQL test also requires `TEST_POSTGRES_URL` and uses only an owned temporary schema. The internal Python `--export-json` option contains the full inventory and should be piped into trusted tooling, never printed to shared logs or committed.

Direct dependencies are pinned in `requirements.txt`; `requirements-lock.txt` also pins the full tested dependency set. The tested Starlette version emits a non-failing deprecation warning about its HTTPX test client; all behavior checks still execute.


