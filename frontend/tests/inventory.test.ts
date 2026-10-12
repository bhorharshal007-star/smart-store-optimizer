import { test } from "node:test";
import assert from "node:assert/strict";
import {
  filterProducts,
  sortProducts,
  validateProduct,
  csvCell,
  api,
  type Product,
} from "../lib/inventory.ts";
const mouse: Product = {
  id: 1,
  name: "Wireless Mouse",
  price: 599,
  quantity: 25,
  min_threshold: 10,
  status: "SUFFICIENT STOCK",
  restock_quantity: 0,
  severity: "healthy",
  inventory_value: 14975,
};
const keyboard: Product = {
  id: 2,
  name: "Keyboard",
  price: 999,
  quantity: 5,
  min_threshold: 10,
  status: "LOW STOCK",
  restock_quantity: 5,
  severity: "warning",
  inventory_value: 4995,
};

test("search ignores case and surrounding whitespace", () => {
  assert.deepEqual(filterProducts([mouse, keyboard], " MOUSE ", "all"), [
    mouse,
  ]);
});
test("search and low-stock filter combine correctly", () => {
  assert.deepEqual(filterProducts([mouse, keyboard], "key", "low"), [keyboard]);
  assert.deepEqual(filterProducts([mouse, keyboard], "mouse", "low"), []);
});
test("healthy filter excludes low-stock products", () => {
  assert.deepEqual(filterProducts([mouse, keyboard], "", "healthy"), [mouse]);
});
test("SKU search accepts displayed IDs, case and surrounding whitespace", () => {
  const largeId = { ...mouse, id: 1234 };
  assert.deepEqual(filterProducts([mouse, keyboard, largeId], " SKU-002 ", "all"), [keyboard]);
  assert.deepEqual(filterProducts([mouse, keyboard, largeId], "sku-1234", "all"), [largeId]);
  assert.deepEqual(filterProducts([mouse, keyboard], "sku-999", "all"), []);
});
test("stockouts remain out of stock when their alert threshold is zero", () => {
  const noAlert: Product = {
    ...mouse, id: 3, name: "Display unit", quantity: 0, min_threshold: 0,
    severity: "critical", inventory_value: 0,
  };
  const lowStockout: Product = {
    ...keyboard, id: 4, name: "Empty keyboard", quantity: 0,
    severity: "critical", restock_quantity: 10, inventory_value: 0,
  };
  const catalog = [mouse, keyboard, noAlert, lowStockout];
  assert.deepEqual(filterProducts(catalog, "", "healthy"), [mouse]);
  assert.deepEqual(filterProducts(catalog, "", "out"), [noAlert, lowStockout]);
  // Threshold alerts keep their documented quantity < threshold boundary.
  assert.deepEqual(filterProducts(catalog, "", "low"), [keyboard, lowStockout]);
  assert.deepEqual(filterProducts(catalog, " SKU-003 ", "out"), [noAlert]);
  assert.deepEqual(filterProducts(catalog, "display", "healthy"), []);
  assert.deepEqual(filterProducts(catalog, "keyboard", "out"), [lowStockout]);
});
test("sorting supports names, ascending stock, descending value and newest products", () => {
  const adapter = { ...mouse, id: 3, name: "Adapter", quantity: 12, inventory_value: 600 };
  const catalog = [mouse, keyboard, adapter];
  const ids = (products: Product[]) => products.map((product) => product.id);
  assert.deepEqual(ids(sortProducts(catalog, "name")), [3, 2, 1]);
  assert.deepEqual(ids(sortProducts(catalog, "stock")), [2, 3, 1]);
  assert.deepEqual(ids(sortProducts(catalog, "value")), [1, 2, 3]);
  assert.deepEqual(ids(sortProducts(catalog, "newest")), [3, 2, 1]);
});
test("equal sort values use a consistent ID order without mutating the catalog", () => {
  const catalog = [{ ...mouse, id: 7 }, { ...mouse, id: 2 }, { ...mouse, id: 5 }];
  const before = structuredClone(catalog);
  for (const sort of ["name", "stock", "value"]) {
    const sorted = sortProducts(catalog, sort);
    assert.deepEqual(sorted.map((product) => product.id), [2, 5, 7]);
    assert.notEqual(sorted, catalog);
    assert.deepEqual(catalog, before);
  }
  assert.deepEqual(sortProducts([], "stock"), []);
});
test("valid product can include zero price, zero quantity and zero threshold", () => {
  assert.equal(
    validateProduct({
      name: "Sample",
      price: 0,
      quantity: 0,
      min_threshold: 0,
    }),
    null,
  );
});
test("negative quantity is rejected before submitting", () => {
  assert.match(validateProduct({ ...mouse, quantity: -1 }) || "", /Quantity/);
});
test("fractional quantity is rejected", () => {
  assert.match(
    validateProduct({ ...mouse, quantity: 1.5 }) || "",
    /whole number/,
  );
});
test("negative threshold and invalid price are rejected", () => {
  assert.match(
    validateProduct({ ...mouse, min_threshold: -1 }) || "",
    /Threshold/,
  );
  assert.match(validateProduct({ ...mouse, price: NaN }) || "", /Price/);
});
test("blank and overlong product names are rejected", () => {
  assert.match(validateProduct({ ...mouse, name: "  " }) || "", /name/);
  assert.match(
    validateProduct({ ...mouse, name: "a".repeat(121) }) || "",
    /120/,
  );
});
test("backend maximum quantity, threshold and price are accepted exactly", () => {
  assert.equal(validateProduct({
    name: "Maximum valid product", price: 10_000_000,
    quantity: 1_000_000, min_threshold: 1_000_000,
  }), null);
});
test("values above backend limits and control characters are rejected", () => {
  assert.match(validateProduct({ ...mouse, quantity: 1_000_001 }) || "", /Quantity/);
  assert.match(validateProduct({ ...mouse, min_threshold: 1_000_001 }) || "", /Threshold/);
  assert.match(validateProduct({ ...mouse, price: 10_000_000.01 }) || "", /Price/);
  for (const character of ["\n", "\t", "\u0000", "\u007f"]) {
    assert.match(validateProduct({ ...mouse, name: `Invalid${character}name` }) || "", /control characters/);
  }
});
test("CSV safely escapes quotes and potential spreadsheet formulas", () => {
  assert.equal(csvCell('USB "Pro"'), '"USB ""Pro"""');
  assert.equal(csvCell("=1+1"), '"\'=1+1"');
  assert.equal(csvCell("@SUM(A1)"), '"\'@SUM(A1)"');
  assert.equal(csvCell(599), '"599"');
});
test("API helper sends mutation to actual backend path and parses response", async () => {
  const prior = globalThis.fetch;
  try {
    globalThis.fetch = async (input, options) => {
      assert.equal(input, "/api/products/1");
      assert.equal(options?.method, "PATCH");
      assert.equal(options?.body, '{"quantity":4}');
      return new Response(JSON.stringify({ ...mouse, quantity: 4 }), {
        status: 200,
      });
    };
    const result = await api<Product>("/products/1", {
      method: "PATCH",
      body: '{"quantity":4}',
    });
    assert.equal(result.quantity, 4);
  } finally {
    globalThis.fetch = prior;
  }
});
test("API helper preserves backend validation errors", async () => {
  const prior = globalThis.fetch;
  try {
    globalThis.fetch = async () =>
      new Response(JSON.stringify({ detail: "Quantity cannot be negative" }), {
        status: 422,
      });
    await assert.rejects(() => api("/products"), /Quantity cannot be negative/);
  } finally {
    globalThis.fetch = prior;
  }
});
test("API helper handles successful empty delete response", async () => {
  const prior = globalThis.fetch;
  try {
    globalThis.fetch = async () => new Response(null, { status: 204 });
    assert.equal(await api("/products/1", { method: "DELETE" }), undefined);
  } finally {
    globalThis.fetch = prior;
  }
});
