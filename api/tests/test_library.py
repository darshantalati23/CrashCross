"""The public dataset catalogue and its loader. Network replies are mocked; live sources are checked
by the opt-in live_library_smoke.py."""

import asyncio
import hashlib
import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from app import library
from app.ingest import parse_upload
from app.main import app
from app.sessions import store
from app.util import limiter
from test_reliability import post_chat

client = TestClient(app)
ENTRIES = library.catalogue()
BUNDLED = [e["id"] for e in ENTRIES.values() if "file" in e]
CSV = b"city;sales\nPune;10\nDelhi;20\nPune;30\n"
ZIPPED_URL = "https://archive.ics.uci.edu/static/public/0/sample.zip"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Every test states the replies it expects; anything else fails rather than reaching the internet."""
    def refuse(request):
        raise AssertionError(f"unexpected request to {request.url}")
    monkeypatch.setattr(library, "_transport", httpx.MockTransport(refuse))
    library._cache.clear()
    library._locks.clear()


def archive(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buffer.getvalue()


@pytest.fixture
def remote(monkeypatch):
    """A downloaded entry on a synthetic file, and a way to choose what its source answers."""
    entry = {"id": "sample", "title": "Sample", "category": "Test", "description": "Synthetic.", "variant": "sample.csv",
             "rows": 3, "columns": 2, "bytes": len(CSV), "url": ZIPPED_URL, "member": "sample.csv", "filename": "sample.csv",
             "sha256": hashlib.sha256(CSV).hexdigest(), "licence": "CC0 1.0", "licence_url": "x", "page": "x", "citation": "x",
             "questions": ["Average sales by city"], "preview": {"columns": [], "rows": []}}
    monkeypatch.setitem(ENTRIES, "sample", entry)
    calls = []

    def serve(handler):
        def recorded(request):
            calls.append(str(request.url))
            return handler(request)
        monkeypatch.setattr(library, "_transport", httpx.MockTransport(recorded))
    serve(lambda request: httpx.Response(200, content=archive({"sample.csv": CSV, "other.csv": b"x"})))
    return entry, serve, calls


def open_dataset(dataset_id="sample", body=None):
    return client.post(f"/api/library/{dataset_id}/sessions", json=body)


# ---- the manifest ---------------------------------------------------------------------------------
def test_listing_needs_no_network_and_reveals_no_addresses_to_fetch():
    listed = client.get("/api/library").json()["datasets"]
    assert 6 <= len(listed) <= 8 and len({d["id"] for d in listed}) == len(listed)
    for dataset in listed:
        assert not {"url", "file", "member", "sha256", "header"} & dataset.keys()
        assert dataset["licence"] and dataset["citation"] and 3 <= len(dataset["questions"]) <= 5
        assert dataset["delivery"] in ("bundled", "downloaded") and len(dataset["version"]) == 12


def test_manifest_entries_are_complete_and_stay_small():
    for entry in ENTRIES.values():
        assert ("file" in entry) != ("url" in entry), entry["id"]
        assert entry["bytes"] <= library.MAX_DOWNLOAD_BYTES and len(entry["sha256"]) == 64
        assert len(entry["preview"]["columns"]) == entry["columns"] and len(entry["preview"]["rows"]) == 3
        notes = set(entry.get("column_notes", {})) | set(entry.get("roles", {}))
        assert notes <= set(entry["preview"]["columns"]), entry["id"]
        if "url" in entry:
            library._approved(entry["url"])
    assert sum(f.stat().st_size for f in library.DATA_DIR.iterdir()) < 100_000


@pytest.mark.parametrize("dataset_id", BUNDLED)
def test_bundled_files_match_their_pins_previews_and_shapes(dataset_id):
    entry = ENTRIES[dataset_id]
    data = (library.DATA_DIR / entry["file"]).read_bytes()
    assert len(data) == entry["bytes"] and hashlib.sha256(data).hexdigest() == entry["sha256"]
    df = parse_upload(entry["filename"], library.as_upload(entry, data), missing=tuple(entry.get("missing", ()))).df
    assert df.shape == (entry["rows"], entry["columns"]) and list(df.columns) == entry["preview"]["columns"]
    first = data.decode("utf-8-sig").splitlines()[1].split(",")
    assert entry["preview"]["rows"][0] == first


@pytest.mark.parametrize("dataset_id", BUNDLED)
def test_bundled_examples_are_answered_without_ai_and_reported(dataset_id):
    entry = ENTRIES[dataset_id]
    session = open_dataset(dataset_id).json()
    path = f"/api/sessions/{session['session_id']}"
    assert session["suggestions"][: len(entry["questions"])] == entry["questions"]
    for question in entry["questions"]:
        reply = post_chat(path, question)
        assert reply["type"] == "answer" and reply["provider"] == "local", (question, reply.get("message"))
    quick = client.post(path + "/report", json={"depth": "quick"}).text
    detailed = client.post(path + "/report", json={"depth": "detailed"}).text
    for report in (quick, detailed, client.get(path + "/export/report.html").text):
        assert entry["sha256"] in report and entry["licence"] in report
    assert len(detailed) > len(quick)
    assert client.get(path + "/export/results.json").json()["source"]["version"] == entry["sha256"][:12]


def test_documented_missing_markers_and_roles():
    session = open_dataset("penguins").json()
    columns = {c["name"]: c for c in session["overview"]["column_info"]}
    assert session["overview"]["missing_cells"] == 19 and columns["bill_length_mm"]["kind"] == "numeric"
    assert (columns["year"]["kind"], columns["year"]["role_source"]) == ("categorical", "inferred")
    assert columns["year"]["role_reason"] == "from the dataset's documentation"
    assert session["source"]["delivery"] == "bundled" and "NA" in " ".join(session["notes"])
    path = f"/api/sessions/{session['session_id']}"
    changed = client.post(path + "/roles", json={"roles": {"island": "text"}}).json()
    kinds = {c["name"]: c["kind"] for c in changed["overview"]["column_info"]}
    assert (kinds["year"], kinds["island"]) == ("categorical", "text")  # one change does not undo the documentation
    assert client.post(path + "/roles", json={"roles": {"year": "numeric"}}).json()["overview"]["kinds"]["numeric"].count("year") == 1


def test_saved_copies_ask_for_the_same_version_and_can_be_restored():
    first = open_dataset("iris").json()
    recipe = {"filters": [{"column": "class", "op": "eq", "value": "Iris-setosa"}], "results": []}
    client.delete(f"/api/sessions/{first['session_id']}")  # as after expiry or a restart
    again = open_dataset("iris", {"version": first["source"]["version"]}).json()
    restored = client.post(f"/api/sessions/{again['session_id']}/restore", json=recipe).json()
    assert restored["scope"]["rows"] == 50 and restored["source"]["id"] == "iris" and restored["skipped"] == []
    refused = open_dataset("iris", {"version": "000000000000"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "dataset_version"


@pytest.mark.parametrize("dataset_id", ["nope", "iris%2F..%2Fsecrets", "https:%2F%2Fexample.com"])
def test_only_listed_ids_are_accepted(dataset_id):
    assert open_dataset(dataset_id).status_code == 404


def test_library_loading_counts_against_the_upload_limits(monkeypatch):
    monkeypatch.setattr(limiter, "allow", lambda *a: False)
    assert open_dataset("iris").json()["error"]["code"] == "rate_limited"


# ---- downloads ------------------------------------------------------------------------------------
def test_a_download_is_verified_parsed_and_shared(remote):
    entry, _, calls = remote
    session = open_dataset().json()
    assert session["source"]["delivery"] == "downloaded" and session["overview"]["rows"] == 3
    assert post_chat(f"/api/sessions/{session['session_id']}", "Average sales by city")["type"] == "answer"
    assert open_dataset().status_code == 200 and calls == [ZIPPED_URL]  # the verified file came from memory

    async def together():
        library._cache.clear()
        return await asyncio.gather(*(library.fetch(entry) for _ in range(5)))
    assert set(asyncio.run(together())) == {CSV} and len(calls) == 2


def test_the_cache_stays_within_its_budget(remote, monkeypatch):
    monkeypatch.setattr(library, "CACHE_BYTES", 10)
    assert open_dataset().status_code == 200 and not library._cache


def failing(response):
    return lambda request: response() if callable(response) else response


@pytest.mark.parametrize("reply,code,words", [
    (httpx.Response(404), "dataset_unavailable", "HTTP 404"),
    (httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>"), "dataset_unavailable", "web page"),
    (httpx.Response(200, content=b"not a zip file"), "dataset_unavailable", "damaged"),
    (httpx.Response(200, content=archive({"else.csv": CSV})), "dataset_unavailable", "expected file"),
    (httpx.Response(200, content=archive({"sample.csv": CSV + b"Goa;99\n"})), "dataset_changed", "pinned version"),
    (httpx.Response(200, content=archive({"sample.csv": b"0" * 3_000_000})), "dataset_too_large", "MB"),
    (httpx.Response(200, headers={"content-length": "999999999"}, content=b""), "dataset_too_large", "MB"),
    (httpx.Response(302, headers={"location": "http://169.254.169.254/latest"}), "dataset_unavailable", "approved"),
    (httpx.Response(302, headers={"location": "https://localhost/x"}), "dataset_unavailable", "approved"),
    (httpx.Response(302, headers={"location": "https://evil.example/archive.ics.uci.edu"}), "dataset_unavailable", "approved"),
    (httpx.Response(302, headers={"location": ZIPPED_URL}), "dataset_unavailable", "too many times"),
])
def test_bad_replies_are_refused_with_a_reason(remote, reply, code, words):
    _, serve, _ = remote
    serve(lambda request: httpx.Response(reply.status_code, headers=reply.headers, content=reply.content))
    before = len(store)
    response = open_dataset()
    error = response.json()["error"]
    assert response.status_code == 502 and error["code"] == code and words in error["message"], error
    assert len(store) == before and not library._cache


def test_an_endless_reply_is_cut_off_while_streaming(remote):
    _, serve, _ = remote
    sent = []

    class Endless(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(1000):
                sent.append(1)
                yield b"x" * 65536

    serve(lambda request: httpx.Response(200, stream=Endless()))
    assert open_dataset().json()["error"]["code"] == "dataset_too_large" and len(sent) < 40


@pytest.mark.parametrize("fault,words", [(httpx.ReadTimeout("slow"), "in time"), (httpx.ConnectError("down"), "reached")])
def test_an_unreachable_source_can_be_retried(remote, fault, words):
    _, serve, _ = remote

    def broken(request):
        raise fault
    serve(broken)
    assert words in open_dataset().json()["error"]["message"]
    serve(lambda request: httpx.Response(200, content=archive({"sample.csv": CSV})))
    assert open_dataset().status_code == 200


def test_an_approved_redirect_is_followed(remote):
    _, serve, calls = remote
    serve(lambda request: httpx.Response(200, content=archive({"sample.csv": CSV})) if request.url.path.endswith("moved.zip")
          else httpx.Response(301, headers={"location": "moved.zip"}))
    assert open_dataset().status_code == 200 and calls[-1].endswith("/0/moved.zip")


def test_a_manifest_shape_mistake_leaves_no_session(remote):
    entry, _, _ = remote
    entry["rows"] = 4
    before = len(store)
    assert open_dataset().json()["error"]["code"] == "dataset_changed" and len(store) == before


@pytest.mark.parametrize("url", ["http://archive.ics.uci.edu/x", "https://user@archive.ics.uci.edu/x",
                                 "https://archive.ics.uci.edu:8443/x", "https://127.0.0.1/x", "file:///etc/passwd"])
def test_only_https_on_listed_hosts_is_ever_requested(url):
    with pytest.raises(library.LibraryError):
        library._approved(url)


def test_manifest_json_is_valid_utf8():
    assert json.loads((library.DATA_DIR / "catalogue.json").read_text(encoding="utf-8"))
