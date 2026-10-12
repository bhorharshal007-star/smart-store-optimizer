"""Small private Vercel Blob transport for conditional inventory snapshots.

The official Python Blob SDK does not expose conditional writes. This wire
contract follows @vercel/blob's put-helpers.ts and api.ts (API version 12).
Private cache=0 reads are documented by Vercel as read-after-write consistent.
No request retries here: a lost write response can have an unknown outcome.
"""

from dataclasses import dataclass
import os
import re
from urllib.parse import quote

import httpx


DEFAULT_PATHNAME = "inventory/smart-store.sqlite3"
MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024
BLOB_API_URL = "https://vercel.com/api/blob/"
REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=10.0, pool=5.0)


@dataclass(frozen=True, slots=True)
class BlobSnapshot:
    data: bytes
    etag: str


class BlobStorageError(Exception):
    """Storage is unavailable, invalid, or the write outcome is uncertain."""


class BlobConflict(BlobStorageError):
    """The service explicitly rejected a stale snapshot's precondition."""


def _valid_etag(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= 1024
        and not value.startswith("W/")
        and "\r" not in value
        and "\n" not in value
    )


class VercelBlobStore:
    def __init__(
        self,
        *,
        token: str,
        store_id: str,
        pathname: str = DEFAULT_PATHNAME,
        max_bytes: int = MAX_SNAPSHOT_BYTES,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        # Only a fixed private Vercel hostname can receive the credential.
        token = token.strip()
        store_id = store_id.strip().removeprefix("store_")
        if not token or "\n" in token or "\r" in token:
            raise BlobStorageError("BLOB_READ_WRITE_TOKEN is required")
        if not re.fullmatch(r"[A-Za-z0-9]+", store_id):
            raise BlobStorageError("BLOB_STORE_ID must identify a private Blob store")
        if (
            not pathname or len(pathname) > 950
            or not re.fullmatch(r"[A-Za-z0-9._/-]+", pathname)
            or any(part in {"", ".", ".."} for part in pathname.split("/"))
        ):
            raise BlobStorageError("BLOB_PATHNAME must be a relative file pathname")
        if not isinstance(max_bytes, int) or max_bytes <= 0:
            raise BlobStorageError("Snapshot size limit must be positive")
        self._token = token
        self._store_id = store_id
        self._pathname = pathname
        self._max_bytes = max_bytes
        self._transport = transport
        self._read_url = (
            f"https://{store_id}.private.blob.vercel-storage.com/"
            f"{quote(pathname, safe='/')}"
        )

    @classmethod
    def from_env(cls) -> "VercelBlobStore":
        return cls(
            token=os.getenv("BLOB_READ_WRITE_TOKEN", ""),
            store_id=os.getenv("BLOB_STORE_ID", ""),
            pathname=os.getenv("BLOB_PATHNAME", DEFAULT_PATHNAME),
        )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT,
            verify=True,
            follow_redirects=False,
            trust_env=False,
            transport=self._transport,
        )

    async def read(self) -> BlobSnapshot | None:
        """Read current private bytes and the ETag from the same response."""
        try:
            async with self._client() as client:
                async with client.stream(
                    "GET", self._read_url,
                    params={"cache": "0"},
                    # A compressed CDN representation can weaken its ETag. Read
                    # the original bytes so conditional saves use a strong version.
                    headers={"Authorization": f"Bearer {self._token}", "Accept-Encoding": "identity"},
                ) as response:
                    if response.status_code == 404:
                        return None
                    if response.status_code != 200:
                        raise BlobStorageError("Inventory storage could not be read")
                    etag = response.headers.get("etag")
                    if not _valid_etag(etag):
                        raise BlobStorageError("Inventory storage returned no valid version")
                    length = response.headers.get("content-length")
                    if length is not None:
                        try:
                            declared_size = int(length)
                        except ValueError:
                            raise BlobStorageError("Inventory storage returned an invalid size") from None
                        if declared_size < 0 or declared_size > self._max_bytes:
                            raise BlobStorageError("Inventory snapshot exceeds the size limit")
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(data) + len(chunk) > self._max_bytes:
                            raise BlobStorageError("Inventory snapshot exceeds the size limit")
                        data.extend(chunk)
                    return BlobSnapshot(bytes(data), etag)
        except httpx.HTTPError:
            # Never include request objects, upstream bodies, or credentials.
            raise BlobStorageError("Inventory storage could not be read") from None

    async def write(self, data: bytes, expected_etag: str | None) -> str:
        """Conditionally save bytes; None creates only when the path is absent."""
        if not isinstance(data, bytes) or not data or len(data) > self._max_bytes:
            raise BlobStorageError("Inventory snapshot has an invalid size")
        if expected_etag is not None and not _valid_etag(expected_etag):
            raise BlobStorageError("Inventory snapshot requires a valid version")
        headers = {
            "Authorization": f"Bearer {self._token}",
            "x-api-version": "12",
            "x-vercel-blob-store-id": self._store_id,
            "x-vercel-blob-access": "private",
            "x-add-random-suffix": "0",
            "x-allow-overwrite": "1" if expected_etag is not None else "0",
            "x-content-type": "application/vnd.sqlite3",
            "Content-Type": "application/octet-stream",
        }
        if expected_etag is not None:
            headers["x-if-match"] = expected_etag
        try:
            async with self._client() as client:
                response = await client.put(
                    BLOB_API_URL,
                    params={"pathname": self._pathname},
                    headers=headers,
                    content=data,
                )
        except httpx.HTTPError:
            raise BlobStorageError("Inventory save could not be confirmed") from None
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        error = payload.get("error")
        if (
            response.status_code == 412
            and isinstance(error, dict)
            and error.get("code") == "precondition_failed"
        ):
            raise BlobConflict("Inventory changed while this request was saving")
        if not 200 <= response.status_code < 300:
            raise BlobStorageError("Inventory save could not be confirmed")
        etag = payload.get("etag")
        if not _valid_etag(etag):
            # A successful upload with a malformed response is still ambiguous.
            raise BlobStorageError("Inventory save returned no valid version")
        return etag
