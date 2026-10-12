# Smart Store Optimizer

A university inventory demo with a **Next.js dashboard and FastAPI Python API**. The Vercel deployment persists its SQLite inventory in a private Vercel Blob snapshot; local development keeps SQLite on disk. The low-stock rule and sales simulator are deterministic. AI pricing, Java concurrency, packing optimization, and Digital Twin are future work.

[Public shared demo](https://smart-store-optimizer.vercel.app) · [GitHub repository](https://github.com/bhorharshal007-star/smart-store-optimizer). Any visitor can change the shared demo inventory.

## What you can do

- Use a bright white dashboard with readable navy/slate text, blue, teal and coral accents, a light sidebar, responsive cards, and scrollable product charts.
- Add, edit and delete products; search by name or displayed SKU; filter by low stock, in stock or out of stock; sort by name, quantity, value or newest product.
- Receive a delivery with the dedicated **Receive stock** action. Enter units received, preview the resulting quantity, and save an increment to the latest stored stock.
- Review current metrics and threshold alerts, export the currently filtered and sorted inventory to CSV, and browse the latest 100 activity entries by action.
- Start with an empty inventory using a guided first-product view. Loading, unavailable data and search results each have their own state.
- Explore hypothetical sales without changing stock. Keyboard navigation includes a skip link, visible focus, modal focus handling and an accessible mobile menu; motion respects the reduced-motion preference.

See [the UI upgrade report](docs/UI_Upgrade_Report.md) for browser checks and screenshots. The earlier [project delivery report](docs/Progress_Report.md) documents the original app and presentation; its test totals predate this upgrade.

## Quick start

Requirements: Python 3.12 and Node.js 24 with npm. Internet access is required for the first dependency installation. Run commands from the extracted `smart-store-optimizer` folder. Keep both terminals open during the demo.

**Terminal 1 — backend (Windows PowerShell)**

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

If `py` is unavailable, use `python` to create the environment. On macOS/Linux, use `python3 -m venv .venv` and `.venv/bin/python` for subsequent Python commands.

`requirements-lock.txt` reproduces the full tested Python dependency set. `requirements.txt` contains only the pinned direct dependencies if you prefer to resolve their transitive packages afresh.

**Terminal 2 — dashboard**

```powershell
cd frontend
npm ci
npm run build
npm start
```

Open **http://localhost:3000**. The dashboard forwards `/api` requests to the backend at `http://127.0.0.1:8000`. API documentation: **http://127.0.0.1:8000/docs**. Set `BACKEND_URL` before building/starting to use another API address.

After the first setup, only the backend server command and `npm start` are needed. Stop each with Ctrl+C. The SQLite data remains on disk. Do not remove or replace the database to restart the server.

On Windows, after the one-time dependency installation and frontend build, the included scripts can run both services in the background:

```powershell
.\start-demo.ps1
.\stop-demo.ps1
```

Run the first command to launch the demo and open its browser page; run the second when finished. Close any manually started demo servers before using `start-demo.ps1`, because it checks that ports 8000 and 3000 are available. The scripts use your local `node` command and `backend\.venv\Scripts\python.exe`, write logs under `.runtime`, and preserve the inventory database. They verify recorded process ownership before stopping services. If your PowerShell execution policy blocks local scripts, the two-terminal commands above remain available.

## Demo in three minutes

1. Open Dashboard. The original five products total **63 units**, **₹58,337**, and **2 low-stock products**.
2. Add a temporary product at **₹149.50**, quantity **2**, minimum threshold **5**. Find it by name or its displayed SKU.
3. Choose **Receive stock**, enter **3**, and confirm. Its quantity becomes **5**, value becomes **₹747.50**, and its low-stock alert clears because equality meets the threshold.
4. Open **Activity**, select **Stock received**, and review the saved delivery. Refresh the browser to check that the product remains saved.
5. In Analytics, simulate selling **8** of this product. Projected quantity is **0** with **3** units of unmet demand; actual stock remains **5**.
6. Delete the temporary product using its confirmation dialog. The original inventory stays intact; the activity history retains the demonstration.

In Inventory, combine search and a stock filter, change the sort order, then select **Export CSV** to download only those displayed products. Out-of-stock products are excluded from the **In stock** filter even when their threshold is zero. Threshold alerts still follow the exact rule `quantity < min_threshold`.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/products` | Products with computed stock status and value |
| POST | `/api/products` | Add a product |
| PATCH | `/api/products/{id}` | Update name, price, quantity, or threshold |
| POST | `/api/products/{id}/restock` | Add received units to the latest saved quantity |
| DELETE | `/api/products/{id}` | Delete a product |
| GET | `/api/low-stock` | Only products strictly below threshold |
| GET | `/api/summary` | Current inventory metrics |
| GET | `/api/activity` | Persisted changes, newest first; optional `limit` from 1–200 |
| POST | `/api/simulate` | Read-only hypothetical sales calculation |

Product input: `{"name":"Wireless Mouse","price":599,"quantity":25,"min_threshold":10}`. Prices are in INR, stored internally as integer paise. Stock quantities and thresholds must be nonnegative integers. Product responses include `status`, `severity`, `restock_quantity`, and `inventory_value` calculated by Python.

Restock input: `{"quantity":3}`. Units received must be a positive integer, and resulting stock cannot exceed 1,000,000. Stock and its `restocked` activity entry commit together; concurrent deliveries preserve each increment. Product prices are limited to ₹10,000,000 with at most two decimal places, and quantities/thresholds to 1,000,000.

Simulation input: `{"sales":[{"product_id":1,"quantity":16}]}`. The API caps projected stock at zero and reports unmet demand. Restock suggestions are `max(0, min_threshold - quantity)`; they restore the configured minimum and do not predict future demand.

## Verification

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

```powershell
cd frontend
npm test
npm run build
```

The UI upgrade verification dated 12 October 2026 included **18 frontend tests**, **47 backend tests**, a successful production build, and actual browser-to-API actions against a separate disposable database. Those historical totals predate the deployment and Blob snapshot tests; current results are reported separately. See [UI_Upgrade_Report.md](docs/UI_Upgrade_Report.md) for the scenarios and boundaries of this verification. Automated tests create temporary databases and do not operate on your saved inventory.

## Project structure

- `frontend/` — Next.js, TypeScript, React, Lucide icons, Recharts, responsive styles
- `backend/app/` — FastAPI routes, validation, SQLAlchemy models, stock logic
- `backend/tests/` — automated API, boundary, validation, simulation and persistence tests
- `docs/` — project scope, academic source details, upgrade report and screenshots
- `start-demo.ps1` / `stop-demo.ps1` — Windows background demo launcher and safe cleanup

## Running and hosting

The public Vercel demo uses `INVENTORY_STORAGE=vercel_blob`, a private Vercel Blob store, and the existing FastAPI API. No Neon account or PostgreSQL setup is required. Its initial snapshot preserves the original SQLite inventory, activity history, settings, and IDs. Any visitor can add, edit, restock, and delete shared inventory; authentication and authorization are future work. Preview deployments are not configured yet.

Blob mode downloads a full snapshot for each inventory request and saves changes with a conditional version check before acknowledging success. It is intended for a small demo, with a 16 MiB snapshot limit and bounded retries for concurrent changes. See [DEPLOYMENT.md](DEPLOYMENT.md) for environment variables, persistence behavior, limits, and optional PostgreSQL support. Local SQLite development remains available.

The local database seeds the five examples once; the hosted app uses the preserved snapshot. Deleting all products does not silently recreate them on restart. The original running store was checked after the upgrade: its five products, 63 units and ₹58,337 value were preserved. The UI shows the most recent 100 activity entries; it is not a full-history reporting or pagination interface. Browser reload persistence was checked during this upgrade; backend restart persistence is covered by automated tests.

## Academic context

MIT ADT University — School of Computing, SY, Group 1905. Team: Harshal Bhor, Shrushti Zurunge, Pranjali Priya, Tushar Darade. Faculty guide: Dr. Abhishek Dhore. See `docs/PROJECT_CONTEXT.md` for the original proposal and the boundary between implemented and future features.




