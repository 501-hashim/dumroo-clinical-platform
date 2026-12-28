import csv
from uuid import uuid4

from clinical_platform import api, db
from clinical_platform.chat import Question
from clinical_platform.disclosure import BLOCK_REASON
from examples.make_sample import build


def test_history_block_explained_and_earlier_import_available(database, tmp_path, monkeypatch):
    prior_reason = BLOCK_REASON.get()
    build(tmp_path, 20)
    earlier = db.ingest(tmp_path, {}, "history-review")[0]
    with (tmp_path / "patients.csv").open("a", newline="") as f:
        csv.writer(f).writerow([str(uuid4()), "1980-01-01", ""])
    latest = db.ingest(tmp_path, {}, "history-review")[0]
    monkeypatch.setattr(api, "translate", lambda *a, **k: {
        "kind": "compiled", "metric": "count", "subject": "",
        "query": "How many patients are there?",
    })
    question = Question(question="How many patients are there?")
    first = api.chat(earlier, question)
    assert first["kind"] == "result" and "20" in first["answer"]
    withheld = api.chat(latest, question)
    assert withheld["kind"] == "suppressed"
    assert withheld["privacy_reason"] == "release_history"
    assert withheld["alternate_dataset"] == str(earlier)
    assert "Earlier released answers" in withheld["answer"]
    assert "21" not in withheld["answer"]
    repeat = api.chat(earlier, question)
    assert repeat["kind"] == "result"
    assert "privacy_reason" not in repeat
    assert BLOCK_REASON.get() == prior_reason


def test_small_cohort_has_distinct_message(database, tmp_path, monkeypatch):
    prior_reason = BLOCK_REASON.get()
    build(tmp_path, 8)
    dataset = db.ingest(tmp_path, {}, "small-review")[0]
    monkeypatch.setattr(api, "translate", lambda *a, **k: {
        "kind": "compiled", "metric": "count", "subject": "",
        "query": "How many patients are there?",
    })
    result = api.chat(dataset, Question(question="How many patients are there?"))
    assert result["privacy_reason"] == "small_group"
    assert "alternate_dataset" not in result
    assert "protected group" in result["answer"]
    assert "8" not in result["answer"]
    assert BLOCK_REASON.get() == prior_reason
