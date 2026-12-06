import pytest

from app import ingest
from test_api import client


def test_projection_keeps_null_records_and_does_not_reinfer_structural_rows():
    raw = b'A,B\r\n"A","B"\r\n"",""\r\n"long\nvalue","caf\xc3\xa9"\r\n'
    parsed = ingest.parse_upload("selected.csv", raw, projected=True)
    assert len(ingest.analysis_view(parsed.df)) == 3
    assert parsed.df.iloc[1].isna().all()
    assert parsed.df.iloc[2].tolist() == ["long\nvalue", "café"]
    assert len(ingest.analysis_view(ingest.parse_upload("standard.csv", raw).df)) == 1


@pytest.mark.parametrize("raw", [b"A,B\n1,2,3\n", b'A,B\n"1,2\n', b"A,B\nN\x00A,B\n", b"A,B\n\xff,2"])
def test_bad_extracted_rows_are_refused(raw):
    result = client.post("/api/sessions", files={"file": ("chosen.csv", raw)}, data={"projected": "true"})
    assert result.status_code == 422


def test_projection_cell_budget_is_checked_before_pandas(monkeypatch):
    monkeypatch.setattr(ingest, "PROJECTED_CELLS", 5)
    with pytest.raises(ingest.IngestError, match="2 rows"):
        ingest.parse_upload("chosen.csv", b"A,B\n1,2\n3,4\n5,6\n", projected=True)
