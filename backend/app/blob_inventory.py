"""Durable private-Blob snapshots behind the unchanged inventory API.

A request owns its temporary SQLite working copy. Successful mutation responses
are withheld until conditional upload succeeds; confirmed conflicts replay the
buffered request against fresh inventory. Ambiguous network failures never retry.
"""

import asyncio
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory

from sqlalchemy.orm import sessionmaker
from starlette.concurrency import run_in_threadpool

from app.blob_transport import BlobConflict, BlobStorageError
from app.database import build_snapshot_engine
from app.models import Base

MAX_WRITE_ATTEMPTS = 8
MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024
MAX_REQUEST_BYTES = 4 * 1024 * 1024


class InvalidSnapshot(Exception):
    pass


def prepare_snapshot(path: Path, data: bytes, initialize):
    if not isinstance(data, bytes) or len(data) > MAX_SNAPSHOT_BYTES or not data.startswith(b"SQLite format 3\x00"):
        raise InvalidSnapshot("Inventory snapshot is missing or invalid")
    path.write_bytes(data)
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
            connection.execute("PRAGMA query_only = ON")
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise InvalidSnapshot("Inventory snapshot failed its integrity check")
            tables = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )}
            if tables != set(Base.metadata.tables):
                raise InvalidSnapshot("Inventory snapshot has an incompatible schema")
            for name, table in Base.metadata.tables.items():
                columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{name}")')}
                if columns != set(table.columns.keys()):
                    raise InvalidSnapshot("Inventory snapshot has incompatible columns")
            if connection.execute("SELECT value FROM app_settings WHERE key='demo_seed_v1'").fetchone() is None:
                raise InvalidSnapshot("Inventory snapshot has no seed marker")
    except sqlite3.Error as error:
        raise InvalidSnapshot("Inventory snapshot cannot be opened") from error
    engine = build_snapshot_engine(path)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        initialize(engine, factory)
    except Exception:
        engine.dispose()
        raise
    return engine, factory


async def send_error(send, status: int, detail: str):
    body = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"),
    ]})
    await send({"type": "http.response.body", "body": body})


class BlobInventoryMiddleware:
    def __init__(self, app, store, initialize):
        self.app = app
        self.store = store
        self.initialize = initialize

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") == "OPTIONS" or scope.get("path") in {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}:
            await self.app(scope, receive, send)
            return
        chunks = []
        body_size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            body_size += len(chunk)
            if body_size > MAX_REQUEST_BYTES:
                await send_error(send, 413, "Request is too large")
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)

        for attempt in range(MAX_WRITE_ATTEMPTS):
            try:
                snapshot = await self.store.read()
                if snapshot is None or not snapshot.etag:
                    raise InvalidSnapshot("Inventory storage is not initialized")
                with TemporaryDirectory(prefix="smart-store-blob-") as temporary:
                    path = Path(temporary).resolve() / "inventory.db"
                    engine, factory = await run_in_threadpool(prepare_snapshot, path, snapshot.data, self.initialize)
                    messages = []
                    received = False

                    async def replay_receive():
                        nonlocal received
                        if not received:
                            received = True
                            return {"type": "http.request", "body": body, "more_body": False}
                        return await receive()

                    async def capture_send(message):
                        messages.append(dict(message))

                    attempt_scope = dict(scope)
                    attempt_scope["state"] = dict(scope.get("state", {}))
                    attempt_scope["state"]["inventory_session_factory"] = factory
                    try:
                        await self.app(attempt_scope, replay_receive, capture_send)
                    finally:
                        await run_in_threadpool(engine.dispose)
                    start = next((message for message in messages if message["type"] == "http.response.start"), None)
                    if start is None:
                        raise InvalidSnapshot("Inventory response could not be completed")
                    if scope["method"] in {"POST", "PATCH", "DELETE"} and 200 <= start["status"] < 300:
                        changed = await run_in_threadpool(path.read_bytes)
                        if changed != snapshot.data:
                            if len(changed) > MAX_SNAPSHOT_BYTES:
                                raise InvalidSnapshot("Inventory storage capacity has been reached")
                            await self.store.write(changed, snapshot.etag)
                    # Nothing is emitted until any required durable write is confirmed.
                    for message in messages:
                        if message["type"] == "http.response.start":
                            message["headers"] = [(key, value) for key, value in message.get("headers", [])
                                                  if key.lower() != b"cache-control"] + [(b"cache-control", b"no-store")]
                        await send(message)
                    return
            except BlobConflict:
                if attempt + 1 == MAX_WRITE_ATTEMPTS:
                    await send_error(send, 409, "Inventory changed during this request. Please retry the action.")
                    return
                # A network error may conceal a successful write: only a confirmed
                # version mismatch may safely replay an increment or create action.
                await asyncio.sleep(random.uniform(0.005, min(0.02 * (attempt + 1), 0.15)))
            except (BlobStorageError, InvalidSnapshot):
                await send_error(send, 503, "Inventory storage is temporarily unavailable. Please try again.")
                return
