# Deploying Smart Store Optimizer

This repository includes a **Vercel Services (beta)** configuration for a Next.js frontend and a FastAPI backend in one project. The configuration is prepared; a hosted deployment and its database still need to be provisioned and verified. Local development remains unchanged.

## Required setup

1. Create a managed PostgreSQL database. Use a separate database or isolated branch for Preview deployments so previews cannot change production inventory.
2. Create the Vercel project with its root at `smart-store-optimizer`, the directory containing `vercel.json`. Do not set the project root to `frontend`. Vercel Services must be available for the project.
3. Set the secret `DATABASE_URL` in the intended Vercel environments to the provider's PostgreSQL connection URL. Prefer its pooled runtime URL with SSL enabled. The backend accepts `postgres://` and `postgresql://` URLs and uses psycopg. Do not commit credentials or put them in a `NEXT_PUBLIC_*` variable.
4. Make the Production URL a public shared demo, as requested: any visitor can view, add, edit, restock, and delete inventory. Keep Preview deployments protected. The demo has no user authentication or roles; production authentication and authorization are future work. The API documentation routes are public in this configuration.
5. If preserving the local inventory, complete the migration below **before the first cloud app launch**. Otherwise the first launch seeds the five demonstration products into an empty database.
6. Deploy, then verify the hosted application using the checklist below. Record the final URL only after these checks pass.

Vercel supplies `VERCEL=1`; do not set it for ordinary local development. The backend requires `DATABASE_URL` in Vercel and will not use a local SQLite file there. For a local launch without `DATABASE_URL`, SQLite remains supported. An ephemeral cloud SQLite file is not durable inventory storage.

## Routing and builds

| Service | Root | Framework / entrypoint |
|---|---|---|
| Frontend | `frontend` | Next.js; `npm ci` and `npm run build` |
| Backend | `backend` | FastAPI; `app.main:app` |

Ordered service rewrites send `/api` and `/api/*`, `/docs`, `/docs/*`, `/redoc`, and `/openapi.json` to the backend. The original path, including `/api`, is preserved. The final catch-all sends all remaining paths to Next.js. The browser uses same-origin `/api` requests, so no public API URL or cross-origin setup is required for this configuration.

`frontend/next.config.ts` skips its local backend rewrite only when `VERCEL=1`. Outside Vercel, it still proxies `/api/*` to `BACKEND_URL`, defaulting to `http://127.0.0.1:8000`. `BACKEND_URL` is not needed on Vercel.

The ignore files exclude dependencies, local databases, credentials, logs, generated builds, and presentation output from source/upload packages. `.vercelignore` also excludes documentation and tests from the runtime upload. Keep the package lockfile and backend requirements in the deployment source.

## Preserve the existing SQLite inventory

Make a backup of `backend/data/inventory.db` and stop inventory writes during the final transfer. From `backend`, preview the source without changing either database:

```powershell
python -m app.migrate_sqlite --source data/inventory.db
```

Set `MIGRATION_DATABASE_URL` securely in the local process to the provider's **direct** PostgreSQL connection URL. Use an empty target database, before the deployed app has seeded its examples, and run:

```powershell
python -m app.migrate_sqlite --source data/inventory.db --apply --target-env MIGRATION_DATABASE_URL
```

The import rejects a nonempty destination and preserves product/activity IDs and the seed marker. The source SQLite database is read-only during this process. Remove the migration secret from the local process when finished. Use the pooled runtime URL as `DATABASE_URL` for the deployed backend.

## Hosted verification

- Confirm `/api/health` returns success and `/openapi.json` is served by FastAPI.
- Confirm the dashboard loads through the same public origin and the browser reports no failed API requests.
- Check the expected products, unit count, low-stock alerts, and inventory value against the chosen database. The unmodified demo has 5 products, 63 units, 2 low-stock products, and ₹58,337 in inventory value.
- On a disposable test product, exercise add, edit, restock, delete, activity, search/filter, and simulation. Refresh the browser to confirm saved data persists; simulation must not change saved quantities.
- Restart/redeploy and verify persistence again. Check the empty-inventory view and a narrow mobile viewport.
- Confirm the Production demo works for a signed-out visitor, including inventory changes. Keep Preview deployments protected and ensure Preview and Production use separate writable inventory.

Local frontend tests and a local production build do not establish hosted PostgreSQL connectivity or successful cloud deployment. Those checks remain part of the deployment verification.

## Continuous integration

The GitHub Actions workflow in `.github/workflows/ci.yml` runs on every push and pull request with read-only repository permission. It installs locked dependencies, runs the frontend tests and production build with Node.js 24, and runs backend tests with Python 3.12 and a disposable PostgreSQL 17 service. `TEST_POSTGRES_URL` points only to that loopback service; each PostgreSQL test owns a random schema. No deployment database or credentials are used.

## References

- [Vercel Services overview](https://vercel.com/docs/services)
- [Services configuration reference](https://vercel.com/docs/services/config-reference)
- [Services routing and path preservation](https://vercel.com/docs/services/routing)
- [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi)

