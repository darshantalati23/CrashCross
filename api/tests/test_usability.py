"""What a first-time visitor reads: starter questions, chart wording and sensible default charts."""

from test_api import client, upload

MARKS = "Name,Section,Total\n" + "".join(f"{name},{section},{total}\n" for name, section, total in
                                        [("Maya", "North", 27), ("Noah", "South", 23), ("Julia", "North", 27), ("Sam", "South", 32)])


def test_starter_questions_never_group_by_labels_that_do_not_repeat():
    ideas = upload("marks.csv", MARKS.encode()).json()["suggestions"]
    assert "Average Total by Section" in ideas and not any("Name" in idea for idea in ideas)


def test_a_small_integer_histogram_has_one_bar_per_value_and_reads_plainly():
    sid = upload("marks.csv", MARKS.encode()).json()["session_id"]
    reply = client.post(f"/api/sessions/{sid}/chat", json={"question": "histogram of Total", "allow_ai": False}).json()
    rows = reply["result"]["table"]["rows"]
    assert {row["bin_start"]: row["count"] for row in rows if row["count"]} == {23: 1, 27: 2, 32: 1} and len(rows) == 10
    assert reply["explanation"].startswith("Distribution of Total, drawn from 4 of 4 rows.")
