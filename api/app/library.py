"""A small catalogue of public datasets that can be analysed without downloading anything yourself.

public_data/catalogue.json is the whole manifest: a dataset is added by adding one entry (and the
file beside it only when it is tiny and its licence allows redistribution). A browser names a
dataset by its catalogue id; the server never fetches an address that came with a request. Every
file, bundled or downloaded, must match the SHA-256 recorded for it, so a source that changes is
reported instead of being analysed under the old description.

Nothing is read or fetched until a dataset is chosen. Verified downloads are kept in a small memory
cache; nothing is written to disk, and a restart simply fetches again.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import zipfile
import zlib
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

DATA_DIR = Path(__file__).with_name("public_data")
ALLOWED_HOSTS = frozenset({"archive.ics.uci.edu"})  # add a host only together with an entry that needs it
MAX_DOWNLOAD_BYTES = 2_000_000  # for a download, and for any file taken out of it
CACHE_BYTES = 1_000_000         # verified files kept in memory; the oldest is dropped first
FETCH_SECONDS = 45              # for one dataset, redirects included
MAX_REDIRECTS = 3
# What a browser is told about an entry. Addresses to fetch, parsing settings and hashes stay here.
_LISTED = ("id", "title", "category", "description", "variant", "rows", "columns", "bytes", "licence", "licence_url",
           "page", "citation", "column_notes", "questions", "preview")
_transport: httpx.AsyncBaseTransport | None = None  # tests substitute a mock
_cache: OrderedDict[str, bytes] = OrderedDict()
_locks: dict[str, asyncio.Lock] = {}


class LibraryError(RuntimeError):
    """A user-facing reason why a catalogue dataset could not be loaded."""

    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code, self.status = code, status


@lru_cache(maxsize=1)
def catalogue() -> dict[str, dict]:
    entries = json.loads((DATA_DIR / "catalogue.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in entries}


def version(entry: dict) -> str:
    """The pinned content, so that a saved copy can ask for exactly the file it was made from."""
    return entry["sha256"][:12]


def describe(entry: dict) -> dict:
    return {**{key: entry[key] for key in _LISTED if key in entry},
            "version": version(entry), "delivery": "bundled" if "file" in entry else "downloaded"}


def provenance(entry: dict) -> dict:
    """What a session, its reports and its exports record about where the data came from."""
    notes = [f"{', '.join(entry['missing'])} in the source file is read as a missing value."] if entry.get("missing") else []
    if "header" in entry:
        notes.append("The source file has no header row; column names follow its documentation.")
    return {**{key: describe(entry).get(key) for key in ("id", "title", "version", "delivery", "variant", "licence", "licence_url", "page",
                                                        "citation", "description", "column_notes", "questions")},
            "language": entry.get("language"), "sha256": entry["sha256"], "notes": notes}


def _too_large() -> LibraryError:
    return LibraryError("dataset_too_large", f"The source sent more than {MAX_DOWNLOAD_BYTES / 1e6:g} MB, so it was not loaded.")


def _unavailable(reason: str) -> LibraryError:
    return LibraryError("dataset_unavailable", f"The dataset could not be retrieved: {reason} Try again, or choose another dataset.")


def _approved(url: str) -> str:
    """Only HTTPS to a listed host, for the first address and for every redirect."""
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        port = 0
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS or port not in (None, 443) or parts.username or parts.password:
        raise _unavailable("its address is not one of the approved sources.")
    return url


async def _download(url: str) -> bytes:
    async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=10), transport=_transport, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            headers = {"User-Agent": "EDAgent-dataset-loader", "Accept-Encoding": "identity"}
            async with client.stream("GET", _approved(url), headers=headers) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code != 200:
                    raise _unavailable(f"its source answered with HTTP {response.status_code}.")
                if response.headers.get("content-type", "").lower().startswith("text/html"):
                    raise _unavailable("its source returned a web page instead of the data file.")
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > MAX_DOWNLOAD_BYTES:
                    raise _too_large()
                received = bytearray()
                async for chunk in response.aiter_bytes(65536):  # the length actually sent is what counts
                    received += chunk
                    if len(received) > MAX_DOWNLOAD_BYTES:
                        raise _too_large()
                return bytes(received)
    raise _unavailable("its source redirected too many times.")


def _member(raw: bytes, name: str) -> bytes:
    """One named file out of a ZIP download. Nothing is written to disk and no other member is read."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if archive.getinfo(name).file_size > MAX_DOWNLOAD_BYTES:
                raise _too_large()
            with archive.open(name) as handle:
                data = handle.read(MAX_DOWNLOAD_BYTES + 1)
    except LibraryError:
        raise
    except (zipfile.BadZipFile, zlib.error, KeyError, EOFError, OSError, NotImplementedError, RuntimeError):
        raise _unavailable("the downloaded archive is damaged or no longer holds the expected file.") from None
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise _too_large()
    return data


def _verified(entry: dict, data: bytes) -> bytes:
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise LibraryError("dataset_changed", f"The file for {entry['title']} no longer matches the pinned version, so it was not "
                                              "loaded. The source may have changed; please choose another dataset.")
    return data


def _remember(key: str, data: bytes) -> None:
    _cache[key] = data
    while sum(map(len, _cache.values())) > CACHE_BYTES:
        _cache.popitem(last=False)


async def fetch(entry: dict) -> bytes:
    """The verified data file of one entry."""
    if "file" in entry:
        return _verified(entry, (DATA_DIR / entry["file"]).read_bytes())
    key = entry["sha256"]
    async with _locks.setdefault(entry["id"], asyncio.Lock()):  # people choosing it together share one download
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        try:
            raw = await asyncio.wait_for(_download(entry["url"]), FETCH_SECONDS)
        except (httpx.TimeoutException, asyncio.TimeoutError):
            raise _unavailable("its source did not answer in time.") from None
        except httpx.HTTPError:
            raise _unavailable("its source could not be reached.") from None
        data = _verified(entry, _member(raw, entry["member"]) if "member" in entry else raw)
        _remember(key, data)
        return data


def as_upload(entry: dict, data: bytes) -> bytes:
    """The bytes handed to the ordinary parser: a header line is added where the source has none."""
    return entry["header"].encode() + b"\n" + data if "header" in entry else data
