# Smart Store Optimizer — UI upgrade

12 October 2026

## Delivered

The dashboard now has a bright white/light theme, navy and slate text, blue/teal/coral accents, a light sidebar, clearer cards and typography, and more generous spacing. Product charts use horizontal bars with room for product labels and scrolling for larger inventories. The empty-inventory view provides a first-product action and three simple setup steps; missing data and unmatched searches have distinct messages.

Inventory work now includes name/SKU search, combined stock filters, four sort orders, add/edit/delete actions, a dedicated delivery form, filtered CSV export, and an Activity page. Restocking adds received units to the latest stored quantity, updates metrics and alerts, and records an activity entry in the same database transaction. Existing stock, currency and simulation calculations still come from the FastAPI backend and SQLite database.

Keyboard support includes a skip link, visible focus indicators, labelled controls, modal focus management and a mobile navigation menu. Layouts adapt to narrow screens, and motion respects the system reduced-motion preference. These were implementation and focused browser checks, not a formal accessibility certification.

## Verification completed

| Check | Observed result |
|---|---|
| Frontend automated tests | **18 passed**, covering search/SKU, combined filters, zero-threshold stockouts, sort order/ties without mutation, validation limits, CSV escaping and API helper behavior |
| Backend automated tests | **47 passed**, covering inventory CRUD, boundaries, validation, values, activity, simulations, persistence and atomic/concurrent restocking |
| Production build | Final optimized build and TypeScript validation passed; both services restarted at localhost:3000 |
| Desktop browser | Inspected at 1440px width; no document-wide horizontal overflow |
| Mobile browser | Inspected at 390px width; no document-wide horizontal overflow |
| Tablet browser | Analytics and stock alerts inspected at 768px; no document-wide horizontal overflow |
| Keyboard behavior | Modal focus trap and Escape dismissal verified; mobile menu initial focus, Escape, and desktop resize recovery verified |
| Backend unavailable | Isolated backend stopped; the frontend showed a connection warning, unavailable metrics, and an enabled retry action |
| Existing store | Original **5 products, 63 units, ₹58,337** preserved at localhost:3000 |
| Existing-store filters and CSV | Lowest-stock sort worked; low-stock filter showed 2 products; exported CSV contained exactly USB Cable and Keyboard |

The following mutation checks used the real frontend and backend at localhost:3001 with a separate disposable database, so the user's existing inventory was preserved:

| Action | Observed result |
|---|---|
| Start with empty inventory | Guided first-product view and zero metrics |
| Add Preview Test Product | ₹149.50, quantity 2, threshold 5; saved with a low-stock alert |
| Enter a restock of 0 | Confirmation disabled |
| Receive 3 units | Quantity 5, no low-stock alert, value ₹747.50 |
| Edit product name and price | ₹175.25 × 5 = ₹876.25; changes survived browser reload |
| Search and activity filtering | SKU-001 found the product; an unmatched search showed no results; Stock received activity showed the delivery |
| Simulate selling 8 units | Projected quantity 0, unmet demand 3; saved quantity remained 5 |
| Cancel, then confirm deletion | Cancellation retained the product; confirmed deletion returned inventory and metrics to empty/zero |

Frontend helper tests use controlled HTTP responses; the browser scenarios above verify actual frontend → FastAPI → SQLite integration. Browser reload persistence was checked directly. Backend app restart persistence and deliberately empty inventory behavior are covered by the automated backend tests. There was no production load test or full assistive-technology audit.

Final build, restart, and browser checks completed. Chart bars render immediately to avoid resize animation distortion. The final production browser reported no console warnings or errors. Temporary test services on ports 3001 and 8001 were stopped, and the main store on port 3000 was rechecked with all original totals preserved.

## Screenshots

- [Desktop dashboard](screenshots/dashboard-desktop.jpg)
- [Empty inventory](screenshots/inventory-empty.jpg)
- [Mobile dashboard](screenshots/dashboard-mobile.jpg)

## Operating limits

This remains a local, unauthenticated university demo. It has no user roles or hardened public hosting configuration. Its local address is available only while the services run on this computer. Public use requires access control and a durable hosted database/service arrangement.

The Activity page loads the newest 100 saved changes and filters that loaded set; older database history has no UI pagination. Restock requests are separate deliveries, so repeating a successful request adds units again. Product quantities and thresholds are capped at 1,000,000, and prices at ₹10,000,000.

Low-stock alerts use `quantity < min_threshold`; equality meets the minimum. Zero units are visibly out of stock and excluded from the In stock filter, including when the minimum is zero. The simulation is deterministic and never writes stock. AI pricing, Java concurrency services, packing optimization and Digital Twin remain future concepts.

Run the app and tests using the [project README](../README.md). The earlier [delivery report](Progress_Report.md) covers the original app and presentation and retains its historical test totals.
