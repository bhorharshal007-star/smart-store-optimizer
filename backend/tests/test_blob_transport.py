"""Private Blob protocol tests; no credentials or external network required."""

import asyncio
import json

import httpx
import pytest

from app.blob_transport import BlobConflict, BlobSnapshot, BlobStorageError, VercelBlobStore


TOKEN = "vercel_blob_rw_TestStore_testonly"


def store(handler, **kwargs):
    return VercelBlobStore(
        token=TOKEN, store_id="store_TestStore", transport=httpx.MockTransport(handler), **kwargs,
    )


def test_uncached_private_read_keeps_matching_bytes_and_exact_etag():
    def handler(request):
        assert request.method == "GET"
        assert request.url.host == "teststore.private.blob.vercel-storage.com"
        assert request.url.path == "/inventory/smart-store.sqlite3"
        assert dict(request.url.params) == {"cache": "0"}
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, content=b"sqlite snapshot", headers={"etag": '"version-1"'})

    assert asyncio.run(store(handler).read()) == BlobSnapshot(b"sqlite snapshot", '"version-1"')


def test_only_a_missing_object_returns_none():
    assert asyncio.run(store(lambda _: httpx.Response(404)).read()) is None


@pytest.mark.parametrize("status", [301, 304, 401, 403, 429, 500])
def test_read_failure_never_falls_back_or_follows_redirect(status):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status, headers={"location": "https://untrusted.example/snapshot"})
    with pytest.raises(BlobStorageError):
        asyncio.run(store(handler).read())
    assert len(calls) == 1


@pytest.mark.parametrize("etag", [None, "", " ", 'W/"weak"'])
def test_read_requires_a_strong_nonempty_etag(etag):
    headers = {} if etag is None else {"etag": etag}
    with pytest.raises(BlobStorageError, match="version"):
        asyncio.run(store(lambda _: httpx.Response(200, content=b"x", headers=headers)).read())


def test_download_enforces_declared_and_actual_size_limits():
    for headers in [{"content-length": "100"}, {"content-length": "2"}]:
        with pytest.raises(BlobStorageError, match="size limit"):
            asyncio.run(store(lambda _: httpx.Response(200, content=b"123456", headers={"etag": '"v1"', **headers}), max_bytes=5).read())


def test_conditional_write_uses_official_headers_and_preserves_etag_quotes():
    def handler(request):
        assert request.method == "PUT"
        assert str(request.url.copy_with(query=None)) == "https://vercel.com/api/blob/"
        assert request.url.params["pathname"] == "inventory/smart-store.sqlite3"
        assert request.headers["x-api-version"] == "12"
        assert request.headers["x-vercel-blob-store-id"] == "TestStore"
        assert request.headers["x-vercel-blob-access"] == "private"
        assert request.headers["x-add-random-suffix"] == "0"
        assert request.headers["x-allow-overwrite"] == "1"
        assert request.headers["x-if-match"] == '"version-1"'
        assert "if-match" not in request.headers
        assert request.content == b"new snapshot"
        return httpx.Response(200, json={"etag": '"version-2"'})
    assert asyncio.run(store(handler).write(b"new snapshot", '"version-1"')) == '"version-2"'


def test_create_only_never_sends_an_unconditional_overwrite():
    def handler(request):
        assert request.headers["x-allow-overwrite"] == "0"
        assert "x-if-match" not in request.headers
        return httpx.Response(200, json={"etag": '"created"'})
    assert asyncio.run(store(handler).write(b"new snapshot", None)) == '"created"'


def test_confirmed_precondition_failure_is_the_only_retryable_conflict():
    def handler(_):
        return httpx.Response(412, json={"error": {"code": "precondition_failed"}})
    with pytest.raises(BlobConflict):
        asyncio.run(store(handler).write(b"new snapshot", '"stale"'))


@pytest.mark.parametrize("status,body", [
    (412, {}), (409, {"error": {"code": "precondition_failed"}}),
    (403, {"error": {"code": "forbidden"}}), (429, {}), (503, {}),
    (200, {}), (200, {"etag": ""}), (200, []),
])
def test_other_write_failures_are_not_retried_or_classified_as_conflicts(status, body):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status, json=body)
    with pytest.raises(BlobStorageError) as failure:
        asyncio.run(store(handler).write(b"new snapshot", '"v1"'))
    assert not isinstance(failure.value, BlobConflict)
    assert len(calls) == 1


def test_lost_write_response_is_sanitized_and_never_retried():
    calls = []
    def handler(request):
        calls.append(request)
        # The server may have saved the bytes before the connection failed.
        raise httpx.ReadTimeout(f"sensitive request {TOKEN}", request=request)
    with pytest.raises(BlobStorageError, match="could not be confirmed") as failure:
        asyncio.run(store(handler).write(b"new snapshot", '"v1"'))
    assert TOKEN not in str(failure.value)
    assert failure.value.__suppress_context__ is True
    assert len(calls) == 1


@pytest.mark.parametrize("store_id,pathname", [
    ("evil.example/", "inventory.db"), ("", "inventory.db"),
    ("valid", "/inventory.db"), ("valid", "../inventory.db"),
    ("valid", "a//inventory.db"), ("valid", "a?token=x"),
])
def test_configuration_cannot_redirect_credentials(store_id, pathname):
    with pytest.raises(BlobStorageError):
        VercelBlobStore(token=TOKEN, store_id=store_id, pathname=pathname)


def test_environment_contract_and_custom_path(monkeypatch):
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", TOKEN)
    monkeypatch.setenv("BLOB_STORE_ID", "store_TestStore")
    monkeypatch.setenv("BLOB_PATHNAME", "preview/inventory.sqlite3")
    configured = VercelBlobStore.from_env()
    assert configured._read_url == "https://TestStore.private.blob.vercel-storage.com/preview/inventory.sqlite3"
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN")
    with pytest.raises(BlobStorageError, match="BLOB_READ_WRITE_TOKEN"):
        VercelBlobStore.from_env()


def test_empty_or_oversized_upload_fails_before_contacting_storage():
    def handler(_):
        pytest.fail("Invalid snapshot must not reach the network")
    for payload in [b"", b"123456"]:
        with pytest.raises(BlobStorageError, match="size"):
            asyncio.run(store(handler, max_bytes=5).write(payload, '"v1"'))
