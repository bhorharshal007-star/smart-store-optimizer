/** Optional pure-JavaScript PostgreSQL transport for the one-time Python snapshot. */
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

const backend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const tableNames = ["products", "activity", "app_settings"];
const quote = (name) => `"${name.replaceAll('"', '""')}"`;

export class ImportRefused extends Error {}

export function readSnapshot(source, python) {
  const venv = path.join(backend, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  const executable = python || process.env.PYTHON_EXECUTABLE || (existsSync(venv) ? venv : "python");
  const result = spawnSync(executable, ["-m", "app.migrate_sqlite", "--source", path.resolve(source), "--export-json"], {
    cwd: backend, encoding: "utf8", maxBuffer: 128 * 1024 * 1024, windowsHide: true,
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  if (result.error || result.status !== 0) {
    // Never relay process stderr: an unexpected dependency failure may contain secrets.
    throw new ImportRefused("Python snapshot export failed; check the source path and Python dependencies with the read-only preview command.");
  }
  let snapshot;
  try { snapshot = JSON.parse(result.stdout); }
  catch { throw new ImportRefused("Python snapshot exporter returned invalid data."); }
  validateSnapshot(snapshot);
  return snapshot;
}

export function validateSnapshot(snapshot) {
  if (snapshot?.version !== 1 || snapshot.initialization_lock !== 1905202610 ||
      Object.keys(snapshot.tables ?? {}).sort().join() !== [...tableNames].sort().join()) {
    throw new ImportRefused("Unrecognized inventory snapshot version or tables.");
  }
  for (const name of tableNames) {
    const schema = snapshot.schema?.[name];
    const rows = snapshot.tables[name];
    if (!Array.isArray(rows) || snapshot.counts?.[name] !== rows.length ||
        !Array.isArray(schema?.columns) || !schema.columns.length ||
        !schema.columns.every((column) => /^[a-z_]+$/.test(column)) ||
        !Array.isArray(schema.json_columns) || !schema.json_columns.every((column) => schema.columns.includes(column)) ||
        typeof schema.create_sql !== "string" || !Array.isArray(schema.index_sql) ||
        rows.some((row) => Object.keys(row).sort().join() !== [...schema.columns].sort().join())) {
      throw new ImportRefused("Inventory snapshot data does not match its schema.");
    }
  }
  if (!snapshot.tables.app_settings.some((row) => row.key === "demo_seed_v1")) {
    throw new ImportRefused("Inventory snapshot is missing its seed marker.");
  }
  for (const name of ["products", "activity"]) {
    const highWater = snapshot.high_water?.[name];
    if (!Number.isSafeInteger(highWater) || highWater < 0 || highWater >= 2147483647 ||
        snapshot.tables[name].some((row) => !Number.isSafeInteger(row.id) || row.id > highWater)) {
      throw new ImportRefused("Inventory snapshot ID sequence is outside the supported range.");
    }
  }
}

export function connectionConfig(raw) {
  let url;
  try { url = new URL(raw.replace(/^postgresql\+psycopg:/, "postgresql:")); }
  catch { throw new ImportRefused("Target must be a valid PostgreSQL URL."); }
  if (!["postgres:", "postgresql:"].includes(url.protocol)) {
    throw new ImportRefused("Target must be PostgreSQL.");
  }
  if (!url.searchParams.has("sslmode")) url.searchParams.set("sslmode", "verify-full");
  return { connectionString: url.toString(), connectionTimeoutMillis: 10000, enableChannelBinding: true };
}

async function ensureEmptyTarget(client, snapshot) {
  const relations = await client.query(`SELECT c.relname AS name, c.relkind AS kind
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = current_schema() AND c.relkind IN ('r', 'p', 'v', 'm', 'f')`);
  if (relations.rows.some((row) => !tableNames.includes(row.name) || !["r", "p"].includes(row.kind))) {
    throw new ImportRefused("Target schema contains unrelated tables or views; use an empty destination.");
  }
  for (const { name } of relations.rows) {
    const columns = await client.query(`SELECT column_name FROM information_schema.columns
      WHERE table_schema = current_schema() AND table_name = $1`, [name]);
    if (columns.rows.map((row) => row.column_name).sort().join() !== [...snapshot.schema[name].columns].sort().join()) {
      throw new ImportRefused("Target table columns do not match this inventory app.");
    }
    if ((await client.query(`SELECT 1 FROM ${quote(name)} LIMIT 1`)).rows.length) {
      throw new ImportRefused("Target database is not empty; existing inventory and history were not changed.");
    }
  }
  return new Set(relations.rows.map((row) => row.name));
}

export async function applySnapshot(client, snapshot) {
  validateSnapshot(snapshot);
  let inTransaction = false;
  try {
    await client.query("BEGIN");
    inTransaction = true;
    await client.query("SET LOCAL lock_timeout = '30s'");
    await client.query("SELECT pg_advisory_xact_lock($1)", [snapshot.initialization_lock]);
    const existing = await ensureEmptyTarget(client, snapshot);
    for (const name of tableNames) {
      if (!existing.has(name)) {
        await client.query(snapshot.schema[name].create_sql);
        for (const sql of snapshot.schema[name].index_sql) await client.query(sql);
      }
    }
    await client.query("LOCK TABLE products, activity, app_settings IN ACCESS EXCLUSIVE MODE");
    await ensureEmptyTarget(client, snapshot);
    for (const name of tableNames) {
      const { columns, json_columns: jsonColumns } = snapshot.schema[name];
      const parameters = columns.map((_, index) => `$${index + 1}`).join(", ");
      const sql = `INSERT INTO ${quote(name)} (${columns.map(quote).join(", ")}) VALUES (${parameters})`;
      for (const row of snapshot.tables[name]) {
        const values = columns.map((column) => jsonColumns.includes(column) ? JSON.stringify(row[column]) : row[column]);
        await client.query(sql, values);
      }
    }
    for (const name of ["products", "activity"]) {
      const result = await client.query(`SELECT n.nspname AS schema_name, c.relname AS sequence_name
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.oid = pg_get_serial_sequence($1, 'id')::regclass`, [name]);
      if (result.rows.length !== 1) throw new ImportRefused("Target is missing a generated ID sequence.");
      const { schema_name: schema, sequence_name: sequence } = result.rows[0];
      await client.query(`ALTER SEQUENCE ${quote(schema)}.${quote(sequence)} RESTART WITH ${snapshot.high_water[name] + 1}`);
    }
    await client.query("COMMIT");
    inTransaction = false;
    return snapshot.counts;
  } catch (error) {
    if (inTransaction) await client.query("ROLLBACK").catch(() => {});
    throw error;
  }
}

export async function main(argv = process.argv.slice(2)) {
  try {
    const { values } = parseArgs({ args: argv, options: {
      source: { type: "string" }, python: { type: "string" },
      apply: { type: "boolean", default: false },
      "target-env": { type: "string", default: "DATABASE_URL" },
    } });
    if (!values.source) throw new ImportRefused("Specify --source with the saved SQLite database path.");
    const snapshot = readSnapshot(values.source, values.python);
    if (!values.apply) {
      console.log(JSON.stringify({ preview: snapshot.counts, id_high_water: snapshot.high_water, target_contacted: false, source_modified: false }));
      return 0;
    }
    const target = process.env[values["target-env"]];
    if (!target) throw new ImportRefused(`Set the ${values["target-env"]} environment variable before applying the import.`);
    const config = connectionConfig(target);
    const { Client } = await import("pg");
    const client = new Client(config);
    try {
      await client.connect();
      const imported = await applySnapshot(client, snapshot);
      console.log(JSON.stringify({ imported, source_modified: false }));
      return 0;
    } finally { await client.end().catch(() => {}); }
  } catch (error) {
    console.error(error instanceof ImportRefused ? `Import refused: ${error.message}` :
      "Import failed; check driver installation, connectivity and database permissions. Database error details are hidden to protect secrets; verify the target before retrying.");
    return 1;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  process.exitCode = await main();
}
