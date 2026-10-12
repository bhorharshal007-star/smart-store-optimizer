# Frontend notes

The dashboard is a Next.js App Router application. All inventory data comes from the Python API; there is no local mock inventory or browser-only persistence.

## Run

Use Node.js 22.6 or newer (verified with 24.14). Start the Python backend on port 8000 first, then run:

```powershell
npm ci
npm run build
npm start
```

Open http://127.0.0.1:3000. For development use `npm run dev`.

`BACKEND_URL` defaults to `http://127.0.0.1:8000`. To use another backend, copy `.env.example` to `.env.local`, edit the URL, then rebuild. The Next.js rewrite keeps browser requests on the same origin.

## Interface

- Dashboard: API summary metrics, product table, inventory health, low-stock list, current stock chart, and activity history.
- Inventory: search, status filter, add, edit price/quantity/threshold, confirmed delete, CSV download.
- Stock Alerts: Python-calculated severity and threshold-based restock suggestions.
- Analytics: current stock comparison and a non-mutating what-if sales simulation.
- System Architecture: working MVP and separately labeled proposed architecture.
- Future Innovations: concepts only; no AI or Java module is represented as implemented.

All mutations save to the backend before refreshing products, summary, alerts, and activity. A successful write followed by a failed refresh is reported as saved with a refresh warning. Product dialogs support keyboard focus containment, Escape, and focus restoration. Reduced-motion preferences are respected.

## Verify

```powershell
npm test
npm run build
```

The 12 frontend unit checks cover search/filter combinations, input validation, CSV formula protection, request construction, backend validation errors, and successful deletion responses. Browser interaction verification is documented in the project progress report.

## Source map

- `app/page.tsx`: application entry.
- `app/layout.tsx`: HTML metadata and global stylesheet.
- `app/globals.css`: responsive design tokens, components, layouts, and mobile breakpoints.
- `components/dashboard.tsx`: dashboard views, product dialogs, charts, simulation, and architecture views.
- `lib/inventory.ts`: API types, request helper, input validation, search/filter, formatting, and safe CSV cell serialization.
- `tests/inventory.test.ts`: frontend helper checks.

This is a local demonstration MVP. Production authentication, authorization, and multiple-admin conflict handling are outside the implemented scope.
