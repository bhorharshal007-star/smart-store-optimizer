# Smart Store Optimizer — delivery and progress report

## Delivered scope

A working local university jury MVP with a Next.js/React/TypeScript dashboard, FastAPI Python backend, SQLAlchemy, and SQLite persistence. The dashboard uses real HTTP responses for products, metrics, alerts, activity, and simulation. It is not a mock dashboard.

Academic details were read from the original **IdeaSpark Poster 1905 (1).pdf** in **Innovative Project Ideas**: Harshal Bhor, Shrushti Zurunge, Pranjali Priya, Tushar Darade; faculty guide Dr. Abhishek Dhore; SY, Group 1905, MIT School of Computing. The current brief supplies MIT ADT University and the five exact Hindi slide titles. The original requirement screenshot was inspected. Earlier assistant answers were exposed as content references by the conversation tool, so additional vision concepts follow the supplied brief rather than unverified quotations.

## Implemented

- Responsive dashboard with product count, unit count, low-stock count, inventory value, inventory health, actual stock chart, recent activity, and quick actions.
- Inventory viewing, creation, quantity/price/threshold editing, deletion with a confirmation dialog, search, stock filtering, and CSV export.
- Five seeded products with the exact requested prices, quantities, and thresholds. Seeding happens once; deleting all products does not reseed on restart.
- Python low-stock rule: `quantity < min_threshold`. Equality is sufficient stock. Suggested restock is `max(0, min_threshold - quantity)`.
- Persistent activity history, stored with the related inventory mutation. Prices are held as integer paise, displayed in INR.
- Stock Alerts with warning/critical severity. Zero stock has critical severity even if a configured zero threshold means it is not below threshold; the threshold comparison remains the source of the low-stock count.
- Read-only what-if sales simulation, including projected quantity, projected status, shortfall, and unmet demand. This is a simulation, not an AI prediction.
- Current architecture and clearly labelled future architecture in the app, standalone editable SVG diagrams, and native editable diagrams in the deck.
- Eleven-slide editable PowerPoint with actual application screenshots, the source Python function, verified API results, native tables, and the five exact Hindi titles.
- Setup documentation and Windows start/stop scripts. The local services are left running at **http://localhost:3000**, with API documentation at **http://127.0.0.1:8000/docs**. These links work only on this computer while the services run.

## Executed verification

| Check | Result |
|---|---|
| Backend Pytest | **33 passed**; one non-failing Starlette/HTTPX deprecation warning |
| Frontend tests | **12 passed**, zero failures |
| Production build and TypeScript | Passed on final source |
| Actual frontend → FastAPI → SQLite edit | Passed |
| Real process stop/restart persistence | Passed; Mouse quantity remained 9 |
| Desktop browser | Checked at requested 1440 × 1050 viewport; no captured console errors on final load |
| Mobile browser | Checked at requested 390 × 844 viewport; page fits, table scrolls inside its card |
| Mobile navigation/architecture | Open/close and route selection verified |
| PowerPoint | Opened in installed Microsoft PowerPoint; 11 slides rendered and Hindi inspected |

Backend coverage includes below/equal/above threshold, negative/fractional/invalid quantities, product creation and updates, price precision, activity, summary changes, persistence across app instances, deletion without reseeding, and non-mutating simulations. Frontend tests cover validation, combined search/filtering, CSV escaping, API request paths, backend errors, and empty delete responses. The frontend tests use simulated HTTP responses to test the request helper; the separate browser checks below verify actual integration.

### Real demo results

| Scenario | Units | Low-stock products | Inventory value |
|---|---:|---:|---:|
| Original five products | 63 | 2 | ₹58,337.00 |
| Wireless Mouse changed from 25 to 9 | 47 | 3 | ₹48,753.00 |
| Mouse set equal to threshold (10) | 48 | 2 | ₹49,352.00 |
| Final restored demo inventory | 63 | 2 | ₹58,337.00 |

The change to 9 units was made in the browser, checked through the actual `/api/products`, `/api/summary`, `/api/low-stock`, and `/api/activity` endpoints, then verified after stopping and restarting both processes with the delivered scripts. Screenshots and JSON evidence are included.

The browser simulator projected Headphones from 18 to 6 after 12 hypothetical sales and suggested 4 restock units. The actual inventory still showed 18. Search returned only Headphones; the low-stock filter reflected the current three, then two alerts.

A synthetic “Jury QA Product” was created in the browser at ₹123.45, quantity 4, threshold 5; its price was updated to ₹129.99 and threshold to 4. The browser delete confirmation and cancellation were checked. The disposable record was then deleted through the real API, and all five original products were verified intact. Activity history intentionally retains these test operations.

During QA, two issues were fixed: mobile grid minimum sizing caused page overflow, and PowerShell JSON timestamp conversion caused ownership checks to skip shutdown. The final mobile page and real stop/start cycle passed after correction. The app also guards against stale refresh/simulation responses and hides the closed mobile menu from keyboard navigation.

## Files and use

- `Smart_Store_Optimizer_Complete.zip`: source project, seed/demo database snapshot, jury deck, diagrams, this report, and verification evidence.
- `Smart_Store_Optimizer_Source.zip`: runnable app source, tests, pinned dependencies, SQLite database snapshot, and setup documentation. Dependencies/build caches are excluded; run the setup commands once.
- `Smart_Store_Optimizer_Jury_Final.pptx`: final editable presentation.
- `Architecture_Current_MVP.svg` and `Architecture_Future_Planned.svg`: editable standalone diagrams; PNG previews are also included.
- `inventory.db`: SQLite snapshot with the original five products and genuine demo activity. Database backup uses SQLite's backup API; archive integrity and database integrity are checked during packaging.
- `evidence/`: real application screenshots, captured API responses, test logs, and check records.

Extract the source ZIP, then follow `smart-store-optimizer/README.md`. On Windows, after first-time setup use `start-demo.ps1`; use `stop-demo.ps1` to stop only the recorded project services. Data remains in `backend/data/inventory.db`.

The frontend uses custom responsive CSS rather than Tailwind; all other preferred MVP components are present. Dark mode is optional and was not added. There is no trained AI model in this release.

## Remaining work and external blockers

**GitHub:** Creation of a private `bhorharshal007-star/smart-store-optimizer` repository was attempted in the signed-in GitHub browser. Automatic approval review rejected creation, saying repository creation was not authorized. No repository was created or source uploaded. The completed source is ready for a specific approval to create and populate that private repository.

**Public deployment:** No public hosted deployment was made. The available Sites workflow uses a Worker runtime and does not directly host this FastAPI + persistent local SQLite architecture. A suitable Python service with a persistent volume (or migration to a managed database) must be configured before a durable live deployment. The local URL is not a public URL. The MVP currently has no login, role separation, or production operations setup.

**Next development milestones:**

1. Add authentication, roles, database migrations, backup/restore procedures, and a persistent hosted environment.
2. Implement Java Spring Boot transaction handling with concurrency/load tests and a PostgreSQL data model.
3. Add a Python dynamic pricing experiment, evaluated against a defined baseline and realistic data.
4. Prototype logistics packing with dynamic programming and measurable packing-efficiency tests.
5. Integrate distributed services; later research Digital Twin, multi-warehouse optimization, and chaos/recovery simulation.

All advanced modules above remain planned. No claim is made that the MVP handles production peak traffic, predicts demand, optimizes prices, or performs logistics packing.
