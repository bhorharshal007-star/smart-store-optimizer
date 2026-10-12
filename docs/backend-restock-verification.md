# Backend restock verification

Verified on 12 October 2026 using the current FastAPI app and SQLite persistence. **All checks passed.**

## Scope

The full backend suite passed **47 tests in 5.68 seconds**. A separate sequential integration run then created a fresh app with its own database at `backend/.test-runs/integration-1084306306ea4cec943a4bd40543e01f/inventory.db`. Neither run contacted the running service or read/modified the live inventory database. The full suite was not repeated for this evidence run.

Python's event-loop socket was blocked by the Windows sandbox, so the isolated checks ran through an approved escalation. The only warning was the existing Starlette HTTPX test-client deprecation warning.

## Independent integration results

| Check | Observed result |
|---|---|
| Database health | `connected` |
| Empty catalog | Deleted the five seed products in the isolated database. Products and alerts were `[]`; product count, unit count, low-stock count, healthy count and value were all zero. History retained 10 events. |
| Create | HTTP 201; new product ID 6, price ₹123.45, 2 units, threshold 5; value ₹246.90 and warning severity. Deleted seed IDs were not reused. |
| Edit | HTTP 200; renamed product, price ₹125.50, 3 units; value ₹376.50. |
| Restock | HTTP 200; received 2 units, changing stock from 3 to 5. At the threshold the product became sufficient/healthy, with no low-stock alert. |
| Metrics | 1 product, 5 units, 0 low-stock products, 1 threshold-sufficient product, value ₹627.50. |
| History | Latest events were `restocked`, `updated`, `created`. Restock snapshots recorded quantities 3 → 5 and values ₹376.50 → ₹627.50. |
| Invalid input | Nine invalid restock payloads returned 422: missing, zero, negative, fractional, boolean, string, null, excessive quantity, and an unexpected field. |
| Missing/overflow | Unknown product returned 404; a delivery that would exceed 1,000,000 units returned 409. Rejections left products and history unchanged. |
| Delete and restart | HTTP 204; reopened the same database through a new app instance. Catalog and alerts remained empty, all metrics remained zero, all 15 history entries were preserved, and no demo products were reseeded. |

The full suite additionally verifies eight simultaneous restocks preserve every delivery, the exact maximum is allowed, activity failures roll back the quantity increment, and restock changes survive restart.

## Frontend contract and reviewed boundaries

- `POST /api/products/{id}/restock` accepts `{"quantity": 2}` and returns the normal product response. Quantity is a strict integer from 1 to 1,000,000; resulting stock must remain at or below 1,000,000. Each successful request is a separate received delivery.
- Product quantities and thresholds are strict integers from 0 to 1,000,000. Prices range from ₹0 to ₹10,000,000 with at most two decimal places and are stored as integer paise.
- Low stock means `quantity < min_threshold`; equality is sufficient. The low-stock endpoint and `low_stock_count` follow this rule.
- Zero units always have `severity: "critical"`. The integration run confirmed that zero stock with threshold zero has `status: "SUFFICIENT STOCK"`, `restock_quantity: 0`, and no threshold alert. The frontend should display this as out of stock using severity/quantity; `healthy_count` is a count of products satisfying the threshold rule and can include this case.
- A guarded SQL increment and its `restocked` history record commit in one transaction. This protects concurrent restock deliveries from lost increments. General product edits still set absolute values; they are not optimistic-concurrency updates.

This document records backend API/persistence evidence. Browser rendering and user-interface checks are separate.
