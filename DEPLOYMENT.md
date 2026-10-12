# Deploying Smart Store Optimizer

The [public shared demo](https://smart-store-optimizer.vercel.app) uses a Next.js frontend and the existing FastAPI backend through **Vercel Services (beta)**. Inventory is persisted as a private SQLite snapshot in **Vercel Blob**. This deployment needs no Neon account or PostgreSQL service. Source: [GitHub repository](https://github.com/bhorharshal007-star/smart-store-optimizer).

Any visitor can view, add, edit, restock, and delete the shared demo inventory. Application authentication and authorization remain future work. Preview deployments are not configured yet; when enabled, protect them and give them separate storage.

## Vercel configuration

Keep the project root at the directory containing `vercel.json`, with both `frontend/` and `backend/` beneath it. Do not set the project root to `frontend`.

Create and connect a **private** Vercel Blob store, then configure these server-side environment variables for Production:

| Variable | Value / purpose |
|---|---|
| `INVENTORY_STORAGE` | `vercel_blob` selects durable Blob snapshots |
| `BLOB_READ_WRITE_TOKEN` | Secret read-write credential for the private store |
| `BLOB_STORE_ID` | Connected store ID; the `store_` prefix is accepted |
| `BLOB_PATHNAME` | Optional; defaults to `inventory/smart-store.sqlite3` |

This adapter uses the read-write token explicitly; a store ID alone is insufficient. Keep the token in Vercel's environment settings, never in Git or a `NEXT_PUBLIC_*` variable. `DATABASE_URL` is not needed for Blob mode. Vercel supplies `VERCEL=1`; do not set it for ordinary local development.

## Preserve existing inventory

The private object starts from a consistent backup of the original SQLite database. This preserves products, all activity, settings, the seed marker, and allocated-ID history. The local database remains separate after this transfer; local and hosted changes do not synchronize automatically.

For a new deployment, pause local writes, create a consistent SQLite backup using SQLite's backup API, and upload it to the configured private pathname before serving inventory requests. Use create-only upload behavior for the initial object and confirm its contents afterward. Do not overwrite an existing hosted inventory as a routine redeploy step.

The snapshot must have the application's recognized schema and persistent seed marker. Missing, corrupt, or incompatible storage returns an unavailable response; the cloud app does not silently create a fresh inventory. An intentionally empty inventory stays empty because its seed marker is preserved.

## How persistence works

For each inventory API request, the backend fetches the complete current private snapshot with the Blob cache bypassed and opens a temporary SQLite working copy. The same FastAPI routes, SQLAlchemy models, validation, stock rules, and activity transactions run against that copy.

After a successful mutation, the backend conditionally uploads the changed snapshot using the version identifier from its read. It releases the success response only after storage confirms the save. If another writer has changed the object, a confirmed version conflict causes the request to be replayed against fresh inventory, with up to eight attempts. Exhausted conflicts return `409`. Unavailable storage or an uncertain write outcome returns `503`; an uncertain write is not automatically replayed. Reload inventory before repeating an action after such a failure, because a lost response can conceal a completed save. Reads and sales simulation do not upload unchanged snapshots.

This is a **small shared-demo storage design**, capped at **16 MiB per snapshot**. Every inventory request downloads the whole database, and a successful change uploads the whole changed database. Activity history contributes to its growth. Concurrent changes contend on one object. Latency and storage operations therefore grow with data size and traffic; this is not a high-traffic database replacement. Keep backups and use a database service if the project grows beyond these limits.

## Routing and local development

| Service | Root | Framework / entrypoint |
|---|---|---|
| Frontend | `frontend` | Next.js; `npm ci` and `npm run build` |
| Backend | `backend` | FastAPI; `app.main:app` |

The ordered service rewrites send `/api`, `/api/*`, `/docs`, `/docs/*`, `/redoc`, and `/openapi.json` to FastAPI while preserving the full path. The final catch-all serves Next.js. Browser API requests stay on the same public origin.

`frontend/next.config.ts` disables its localhost proxy only when `VERCEL=1`. Local development continues to use `BACKEND_URL`, defaulting to `http://127.0.0.1:8000`, and the backend defaults to `backend/data/inventory.db` when Blob mode and `DATABASE_URL` are unset. Local temporary SQLite files are working copies only in Blob mode; the private Blob object is the durable source.

The ignore files exclude credentials, local databases, dependencies, logs, generated builds, and presentation output. `.vercelignore` also excludes reference documentation and tests from runtime uploads.

## Verification after deployment

- Check `/api/health`, FastAPI documentation, and dashboard API requests through the public origin.
- Compare products, summary, and activity with the transferred snapshot. The original baseline is 5 products, 63 units, 2 low-stock products, and ₹58,337 in inventory value; shared visitors can change it afterward.
- Use a disposable product to test add, edit, restock, delete, activity, search/filter, and read-only simulation. Refresh and redeploy to check durable persistence.
- Exercise concurrent restocks and confirm the final quantity and activity include every successful delivery. Check that stale-version uploads are rejected.
- Check the empty-inventory view and mobile layout using isolated test storage, not by clearing the shared demo.
- Confirm the Production URL works for a signed-out visitor. If Preview deployments are added, protect them and use a separate private object or store.

Local tests alone do not establish a successful hosted deployment. Hosted verification results and test totals are reported separately.

## Optional advanced PostgreSQL mode

PostgreSQL support and the SQLite-to-PostgreSQL importer remain available as an alternative for future growth; they are not prerequisites for this Vercel demo. To use that mode, unset `INVENTORY_STORAGE=vercel_blob` and provide a persistent `DATABASE_URL`. See [backend/README.md](backend/README.md) for pooler/TLS settings, migration guards, and opt-in parity tests. Import into an empty target before its first database-mode startup to preserve saved local inventory.

## Continuous integration

The GitHub Actions workflow runs on pushes and pull requests with read-only repository permission. It installs locked dependencies, runs frontend tests and a production build with Node.js 24, and runs Python 3.12 backend tests. Blob transport and snapshot tests use isolated local fakes, not the live inventory. A disposable PostgreSQL 17 service also exercises the optional database mode; its test-only URL never uses deployment credentials.

## References

- [Vercel Services configuration](https://vercel.com/docs/services/config-reference)
- [Service routing and path preservation](https://vercel.com/docs/services/routing)
- [Private Blob storage](https://vercel.com/docs/vercel-blob/private-storage)
- [Consistent private Blob reads](https://vercel.com/changelog/vercel-blob-now-supports-consistent-reads-on-private-storage)
- [Blob conditional writes](https://vercel.com/docs/vercel-blob#conditional-writes)
