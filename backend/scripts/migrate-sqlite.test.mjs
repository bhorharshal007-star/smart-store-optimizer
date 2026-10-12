/** No external connections unless TEST_POSTGRES_URL explicitly opts in. */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { after, before, test } from "node:test";

import { ImportRefused, applySnapshot, connectionConfig, readSnapshot, validateSnapshot } from "./migrate-sqlite.mjs";

const backend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const testRoot = path.join(backend, ".test-runs");
const venv = path.join(backend, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const python = process.env.PYTHON_EXECUTABLE || (existsSync(venv) ? venv : "python");
const names = ["products", "activity", "app_settings"];
const unusualName = "Desk lamp'; DROP TABLE products; -- दिवा";
const hash = (filename) => createHash("sha256").update(readFileSync(filename)).digest("hex");
let ownedDirectory;
let source;
let sourceHash;
let snapshot;

before(() => {
  mkdirSync(testRoot, { recursive: true });
  ownedDirectory = mkdtempSync(path.join(testRoot, "node-migration-"));
  source = path.join(ownedDirectory, "saved.db");
  const setup = spawnSync(python, ["-c", `
from pathlib import Path
import sys
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.main import create_app

source = Path(sys.argv[1])
api = create_app(f"sqlite:///{source.as_posix()}")
with TestClient(api) as client:
    response = client.post("/api/products", json={
        "name": sys.argv[2], "price": "123.45", "quantity": 3, "min_threshold": 4,
    })
    assert response.status_code == 201
    assert client.delete(f"/api/products/{response.json()['id']}").status_code == 204
    assert client.patch("/api/products/1", json={"name": sys.argv[2], "price": "600.25", "quantity": 2}).status_code == 200
    with api.state.engine.begin() as connection:
        connection.execute(text("DELETE FROM activity WHERE id = (SELECT max(id) FROM activity)"))
        connection.execute(text("INSERT INTO app_settings (key, value) VALUES (:key, :value)"),
                           {"key": "custom_setting", "value": "Keep Unicode: \\u0926\\u093f\\u0935\\u093e"})
`, source, unusualName], {
    cwd: backend, encoding: "utf8", windowsHide: true, timeout: 30000,
    env: { ...process.env, DATABASE_URL: "", VERCEL: "", PYTHONIOENCODING: "utf-8" },
  });
  assert.equal(setup.status, 0, setup.stderr || setup.error?.message);
  sourceHash = hash(source);
  snapshot = readSnapshot(source, python);
});

after(() => {
  if (!ownedDirectory) return;
  // Resolve and verify this generated child before recursively removing it.
  const resolved = realpathSync(ownedDirectory);
  assert.equal(path.dirname(resolved), realpathSync(testRoot));
  assert.match(path.basename(resolved), /^node-migration-[A-Za-z0-9_-]+$/);
  rmSync(resolved, { recursive: true });
});

test("real SQLite export preserves exact schema, JSON, Unicode, and deleted ID high-water marks", () => {
  assert.equal(snapshot.version, 1);
  assert.equal(snapshot.initialization_lock, 1905202610);
  assert.deepEqual(snapshot.counts, { products: 5, activity: 7, app_settings: 2 });
  assert.deepEqual(snapshot.high_water, { products: 6, activity: 8 });
  assert.deepEqual(snapshot.schema.products.columns, ["id", "name", "price_cents", "quantity", "min_threshold"]);
  assert.deepEqual(snapshot.schema.activity.columns, ["id", "product_id", "product_name", "action", "details", "created_at", "before", "after"]);
  assert.deepEqual(snapshot.schema.app_settings.columns, ["key", "value"]);
  assert.deepEqual(snapshot.schema.activity.json_columns, ["before", "after"]);
  assert.deepEqual(snapshot.schema.products.json_columns, []);
  assert.match(snapshot.schema.products.create_sql, /id SERIAL NOT NULL/);
  assert.match(snapshot.schema.products.create_sql, /CHECK \(quantity >= 0 AND quantity <= 1000000\)/);
  assert.match(snapshot.schema.products.create_sql, /CHECK \(price_cents >= 0 AND price_cents <= 1000000000\)/);
  assert.match(snapshot.schema.activity.create_sql, /before JSON/);
  assert.match(snapshot.schema.activity.create_sql, /after JSON/);
  assert.ok(names.every((name) => Array.isArray(snapshot.schema[name].index_sql)));
  assert.equal(snapshot.tables.products[0].name, unusualName);
  assert.equal(snapshot.tables.products[0].price_cents, 60025);
  const created = snapshot.tables.activity.find((event) => event.action === "created");
  const deleted = snapshot.tables.activity.find((event) => event.action === "deleted");
  assert.equal(created.before, null);
  assert.equal(created.after.name, unusualName);
  assert.equal(created.after.price, 123.45);
  assert.deepEqual(deleted.before, created.after);
  assert.equal(deleted.after, null);
  assert.equal(snapshot.tables.app_settings.find((row) => row.key === "custom_setting").value, "Keep Unicode: दिवा");
  assert.equal(hash(source), sourceHash);
});

test("repeated readSnapshot calls leave the saved SQLite file unchanged", () => {
  assert.deepEqual(readSnapshot(source, python), snapshot);
  assert.equal(hash(source), sourceHash);
});

test("snapshot subprocess errors hide source paths and underlying stderr", () => {
  const secretName = "never-print-this-source-secret";
  assert.throws(() => readSnapshot(path.join(ownedDirectory, `${secretName}.db`), python), (error) => {
    assert.ok(error instanceof ImportRefused);
    assert.match(error.message, /snapshot export failed/);
    assert.ok(!error.message.includes(secretName));
    assert.ok(!error.message.includes(ownedDirectory));
    return true;
  });
});

test("connection configuration preserves encoded credentials and explicit SSL while defaulting to verified TLS", () => {
  for (const scheme of ["postgres", "postgresql", "postgresql+psycopg"]) {
    const config = connectionConfig(`${scheme}://store:p%40ss%3Aword%2F%25@db.invalid:5432/inventory?application_name=inventory-test`);
    const parsed = new URL(config.connectionString);
    assert.equal(decodeURIComponent(parsed.password), "p@ss:word/%");
    assert.equal(parsed.searchParams.get("sslmode"), "verify-full");
    assert.equal(parsed.searchParams.get("application_name"), "inventory-test");
    assert.equal(config.connectionTimeoutMillis, 10000);
    assert.equal(config.enableChannelBinding, true);
  }
  for (const sslmode of ["disable", "require", "verify-ca", "verify-full"]) {
    const config = connectionConfig(`postgresql://store:password@db.invalid/inventory?sslmode=${sslmode}`);
    assert.equal(new URL(config.connectionString).searchParams.get("sslmode"), sslmode);
  }
});

test("bad target URLs return safe errors without exposing passwords", () => {
  for (const raw of ["postgresql://user:never-print-password@host:invalid/store", "mysql://user:never-print-password@host/store", null]) {
    assert.throws(() => connectionConfig(raw), (error) => {
      assert.ok(error instanceof ImportRefused);
      assert.ok(!error.message.includes("never-print-password"));
      return true;
    });
  }
});

test("validation rejects malformed counts, markers, tables, and ID ranges", () => {
  const mutations = [
    (value) => { value.version = 2; },
    (value) => { value.counts.products += 1; },
    (value) => { value.tables.unrelated = []; },
    (value) => { value.tables.app_settings[0].key = "missing_marker"; value.tables.app_settings[1].key = "also_missing"; },
    (value) => { value.high_water.products = 1; },
    (value) => { value.high_water.activity = 2147483647; },
    (value) => { value.tables.products[0].id = Number.MAX_SAFE_INTEGER + 1; },
    (value) => { value.schema.products.columns.push("unexpected"); },
  ];
  for (const mutate of mutations) {
    const invalid = structuredClone(snapshot);
    mutate(invalid);
    assert.throws(() => validateSnapshot(invalid), ImportRefused);
  }
});

class FakeClient {
  constructor(options = {}) {
    this.options = options;
    this.calls = [];
    this.tables = new Set(options.existingTables || []);
    this.locked = false;
  }

  async query(sql, values = []) {
    this.calls.push({ sql, values });
    if (this.options.failWhen?.(sql, values)) throw this.options.failure;
    if (sql === "ROLLBACK" && this.options.rollbackFails) throw new Error("Rollback connection lost");
    if (sql.includes("c.relkind IN")) {
      return { rows: this.options.relations || [...this.tables].map((name) => ({ name, kind: "r" })) };
    }
    if (sql.includes("information_schema.columns")) {
      const columns = this.options.wrongColumns ? ["wrong_column"] : snapshot.schema[values[0]].columns;
      return { rows: columns.map((column_name) => ({ column_name })) };
    }
    const create = sql.match(/CREATE TABLE\s+"?([a-z_]+)"?/);
    if (create) this.tables.add(create[1]);
    if (sql.startsWith("LOCK TABLE")) this.locked = true;
    if (sql.startsWith("SELECT 1 FROM")) {
      return { rows: this.options.nonempty || (this.locked && this.options.nonemptyAfterLock) ? [{ exists: 1 }] : [] };
    }
    if (sql.includes("pg_get_serial_sequence")) {
      if (this.options.missingSequence === values[0]) return { rows: [] };
      return { rows: [{
        schema_name: this.options.sequenceSchema || "owned_schema",
        sequence_name: this.options.sequenceName || `${values[0]}_id_seq`,
      }] };
    }
    return { rows: [] };
  }
}

test("successful import takes locks, creates the authoritative schema, binds values, and commits after sequence restoration", async () => {
  const client = new FakeClient();
  assert.deepEqual(await applySnapshot(client, snapshot), snapshot.counts);
  assert.equal(client.calls[0].sql, "BEGIN");
  assert.equal(client.calls[1].sql, "SET LOCAL lock_timeout = '30s'");
  assert.deepEqual(client.calls[2], { sql: "SELECT pg_advisory_xact_lock($1)", values: [1905202610] });
  for (const name of names) assert.equal(client.calls.filter((call) => call.sql === snapshot.schema[name].create_sql).length, 1);
  assert.equal(client.calls.filter((call) => call.sql.includes("c.relkind IN")).length, 2);
  const insertAt = client.calls.findIndex((call) => call.sql.startsWith("INSERT INTO"));
  assert.ok(client.calls.findIndex((call) => call.sql.startsWith("LOCK TABLE")) < insertAt);
  const inserts = client.calls.filter((call) => call.sql.startsWith("INSERT INTO"));
  assert.equal(inserts.length, 14);
  assert.ok(inserts.every((call) => !call.sql.includes(unusualName)));
  const productInsert = inserts.find((call) => call.sql.startsWith('INSERT INTO "products"'));
  assert.deepEqual(productInsert.values, [1, unusualName, 60025, 2, 10]);
  const activityInserts = inserts.filter((call) => call.sql.startsWith('INSERT INTO "activity"'));
  for (let index = 0; index < activityInserts.length; index++) {
    const row = snapshot.tables.activity[index];
    const call = activityInserts[index];
    assert.equal(call.values[6], JSON.stringify(row.before));
    assert.equal(call.values[7], JSON.stringify(row.after));
  }
  assert.equal(activityInserts[0].values[6], "null", "JSON null must not become SQL NULL");
  assert.equal(client.calls.at(-1).sql, "COMMIT");
  const sequenceRestarts = client.calls.filter((call) => call.sql.startsWith("ALTER SEQUENCE"));
  assert.deepEqual(sequenceRestarts.map((call) => call.sql), [
    'ALTER SEQUENCE "owned_schema"."products_id_seq" RESTART WITH 7',
    'ALTER SEQUENCE "owned_schema"."activity_id_seq" RESTART WITH 9',
  ]);
  assert.ok(client.calls.indexOf(sequenceRestarts[0]) > client.calls.indexOf(inserts.at(-1)));
  assert.ok(!client.calls.some((call) => call.sql === "ROLLBACK"));
});

test("existing empty compatible tables are reused without schema recreation", async () => {
  const client = new FakeClient({ existingTables: names });
  await applySnapshot(client, snapshot);
  assert.ok(!client.calls.some((call) => call.sql.includes("CREATE TABLE")));
  assert.equal(client.calls.at(-1).sql, "COMMIT");
});

test("nonempty targets and writes appearing before the locked recheck are refused before copying rows", async () => {
  for (const options of [{ existingTables: names, nonempty: true }, { nonemptyAfterLock: true }]) {
    const client = new FakeClient(options);
    await assert.rejects(applySnapshot(client, snapshot), /Target database is not empty/);
    assert.equal(client.calls.at(-1).sql, "ROLLBACK");
    assert.ok(!client.calls.some((call) => call.sql.startsWith("INSERT INTO")));
    assert.ok(!client.calls.some((call) => call.sql === "COMMIT"));
  }
});

test("unrelated tables, views, foreign tables, and incompatible columns are refused", async () => {
  for (const options of [
    { relations: [{ name: "unrelated", kind: "r" }] },
    { relations: [{ name: "products", kind: "m" }] },
    { relations: [{ name: "activity", kind: "f" }] },
    { existingTables: names, wrongColumns: true },
  ]) {
    const client = new FakeClient(options);
    await assert.rejects(applySnapshot(client, snapshot), ImportRefused);
    assert.equal(client.calls.at(-1).sql, "ROLLBACK");
    assert.ok(!client.calls.some((call) => call.sql.startsWith("INSERT INTO")));
  }
});

test("write failures roll back and preserve the original error even when rollback also fails", async () => {
  for (const rollbackFails of [false, true]) {
    const failure = new Error("Simulated activity write failure");
    const client = new FakeClient({
      failure, rollbackFails, failWhen: (sql) => sql.startsWith('INSERT INTO "activity"'),
    });
    await assert.rejects(applySnapshot(client, snapshot), (error) => error === failure);
    assert.equal(client.calls.at(-1).sql, "ROLLBACK");
    assert.ok(client.calls.some((call) => call.sql.startsWith('INSERT INTO "products"')));
    assert.ok(!client.calls.some((call) => call.sql === "COMMIT"));
  }
});

test("a missing second sequence rolls back after the first transactional restart", async () => {
  const client = new FakeClient({ missingSequence: "activity" });
  await assert.rejects(applySnapshot(client, snapshot), /missing a generated ID sequence/);
  assert.ok(client.calls.some((call) => call.sql === 'ALTER SEQUENCE "owned_schema"."products_id_seq" RESTART WITH 7'));
  assert.equal(client.calls.at(-1).sql, "ROLLBACK");
  assert.ok(!client.calls.some((call) => call.sql === "COMMIT"));
});

test("sequence identifiers are quoted even when database names contain punctuation", async () => {
  const client = new FakeClient({ sequenceSchema: 'odd"schema', sequenceName: 'seq"; --' });
  await applySnapshot(client, snapshot);
  const alterations = client.calls.filter((call) => call.sql.startsWith("ALTER SEQUENCE"));
  assert.deepEqual(alterations.map((call) => call.sql), [
    'ALTER SEQUENCE "odd""schema"."seq""; --" RESTART WITH 7',
    'ALTER SEQUENCE "odd""schema"."seq""; --" RESTART WITH 9',
  ]);
});

test("invalid snapshots are refused without beginning a transaction", async () => {
  const client = new FakeClient();
  const invalid = structuredClone(snapshot);
  invalid.high_water.products = 0;
  await assert.rejects(applySnapshot(client, invalid), ImportRefused);
  assert.deepEqual(client.calls, []);
});

test("PostgreSQL imports preserve data, roll back failures, refuse repeat imports, and retain sequence high-water marks", {
  skip: process.env.TEST_POSTGRES_URL?.trim() ? false : "Set TEST_POSTGRES_URL to opt in; DATABASE_URL is never a fallback",
  timeout: 90000,
}, async () => {
  // A direct test endpoint must allow CREATE SCHEMA and search_path startup options.
  const { Client } = await import("pg");
  const schema = `sso_node_${randomUUID().replaceAll("-", "")}`;
  assert.match(schema, /^sso_node_[a-f0-9]{32}$/);
  const admin = new Client(connectionConfig(process.env.TEST_POSTGRES_URL.trim()));
  let client;
  let created = false;
  await admin.connect();
  try {
    await admin.query(`CREATE SCHEMA "${schema}"`);
    created = true;
    const isolated = new URL(connectionConfig(process.env.TEST_POSTGRES_URL.trim()).connectionString);
    isolated.searchParams.set("options", `-csearch_path=${schema}`);
    client = new Client(connectionConfig(isolated.toString()));
    await client.connect();
    const isolation = await client.query(
      "SELECT current_schema() = $1 AS schema_matches, current_schemas(false) = ARRAY[$1]::name[] AS path_matches", [schema],
    );
    assert.deepEqual(isolation.rows[0], { schema_matches: true, path_matches: true });

    const invalid = structuredClone(snapshot);
    // Fail after the first product INSERT, so rollback must also undo copied data.
    invalid.tables.products[1].quantity = -1;
    await assert.rejects(applySnapshot(client, invalid));
    assert.equal((await client.query("SELECT to_regclass('products') AS existing")).rows[0].existing, null);
    assert.deepEqual(await applySnapshot(client, snapshot), snapshot.counts);
    for (const name of names) {
      const key = name === "app_settings" ? "key" : "id";
      const saved = await client.query(`SELECT * FROM "${name}" ORDER BY "${key}"`);
      assert.deepEqual(saved.rows, snapshot.tables[name]);
    }
    const jsonNull = await client.query('SELECT "before" IS NULL AS sql_null FROM activity WHERE id = $1', [snapshot.tables.activity[0].id]);
    assert.equal(jsonNull.rows[0].sql_null, false);
    await assert.rejects(applySnapshot(client, snapshot), /Target database is not empty/);
    assert.equal((await client.query("SELECT count(*)::integer AS count FROM products")).rows[0].count, 5);

    const added = await client.query(
      "INSERT INTO products (name, price_cents, quantity, min_threshold) VALUES ($1, $2, $3, $4) RETURNING id",
      ["After migration", 999, 1, 10],
    );
    assert.ok(added.rows[0].id > snapshot.high_water.products);
    const event = await client.query(
      'INSERT INTO activity (product_id, product_name, action, details, created_at, "before", "after") VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id',
      [added.rows[0].id, "After migration", "created", "Test entry", new Date().toISOString(), "null", JSON.stringify({ quantity: 1 })],
    );
    assert.ok(event.rows[0].id > snapshot.high_water.activity);
    assert.equal(hash(source), sourceHash);
  } finally {
    try {
      if (client) await client.end().catch(() => {});
      if (created) await admin.query(`DROP SCHEMA "${schema}" CASCADE`);
    } finally { await admin.end(); }
  }
});
