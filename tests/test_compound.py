import csv

import pytest

from clinical_platform import db, planner
from clinical_platform.api import Question, chat
from examples.make_sample import HEADERS, build

COMPOUND = (
    "How many patients aged 18 or over when they started metformin, with type 2 diabetes, "
    "had at least one HbA1c above 5.7% after their first metformin date?"
)


@pytest.mark.parametrize("question,timing,age", [
    (COMPOUND, "after", 18),
    (COMPOUND.replace("18 or over", "65 or older").replace("metformin", "lisinopril")
     .replace("type 2 diabetes", "hypertension").replace("HbA1c above 5.7%", "creatinine above 1.2 mg/dL"), "after", 65),
    ("How many patients had HbA1c at least 6% on or after their first metformin?", "on_or_after", 0),
    ("How many patients had glucose below 100 mg/dL before first metformin?", "before", 0),
    ("How many patients had glucose below 100 mg/dL on or before first metformin?", "on_or_before", 0),
    ("How many patients had HbA1c above 7% after their first recorded type 2 diabetes diagnosis?", "after", 0),
    ("How many patients with asthma aged 18 and older first started metformin and had HbA1c above 7%?", "any", 18),
])
def test_composable_lab_existence(question, timing, age):
    plan = planner.parse(question)
    assert "kind" not in plan, plan
    assert plan["lab_timing"] == timing
    assert plan["minimum"] == age
    assert plan["windows"] is None
    statement, args, sources = planner.compile_query("dataset", plan)
    assert "EXISTS" in statement and "o.pid=a.pid" in statement
    if plan["anchor"] == "medication":
        assert args["ingredient"] in {"metformin", "lisinopril"}
    else:
        assert args["diagnosis"] == "44054006"
    assert "observations" in sources


@pytest.mark.parametrize("suffix", [
    " without asthma", " or glucose below 100 mg/dL", " in Mumbai",
    " and HbA1c below 9%", " within 30 days", " and show each patient",
])
def test_never_discard_extra_constraints(suffix):
    plan = planner.parse(COMPOUND.rstrip("?") + suffix + "?")
    assert plan.get("kind") in {"unsupported", "clarify"}


def test_compound_boundaries_and_review(database, tmp_path, monkeypatch):
    rows = build(tmp_path, 70)
    rows["conditions"] = [r for i, r in enumerate(rows["conditions"]) if i // 10 != 2]
    rows["observations"] = []
    for i, patient in enumerate(rows["patients"]):
        group = i // 10
        if group == 1:
            patient[1] = "2001-06-15"
        day, value, unit = {
            0: ("2018-06-16", "5.8", "%"),
            1: ("2018-06-16", "5.8", "%"),
            2: ("2018-06-16", "5.8", "%"),
            3: ("2018-06-16", "5.7", "%"),
            4: ("2018-06-15", "5.8", "%"),
            5: ("2018-06-14", "5.8", "%"),
            6: ("2018-06-16", "5.8", "mg/dL"),
        }[group]
        row = [day, patient[0], "", "4548-4", "HbA1c", value, unit, "numeric"]
        rows["observations"].append(row)
        if group == 0:
            rows["observations"].append(row.copy())
    for table, records in rows.items():
        with (tmp_path / (table + ".csv")).open("w", newline="", encoding="utf8") as f:
            writer = csv.writer(f)
            writer.writerow(HEADERS[table].split(","))
            writer.writerows(records)
    dataset = db.ingest(tmp_path, {}, "compound")[0]
    monkeypatch.setattr(planner, "interpret", lambda _: dict(anchor="medication", measure="count", group="none"))
    review = chat(dataset, Question(question=COMPOUND))
    assert review["kind"] == "review", review
    result = chat(dataset, Question(question=review["proposal"], run_id=review["plan_id"]))
    assert result["kind"] == "result", result
    assert result["answer"] == "Count distinct patients\n10 patients"
    assert "strictly after" in result["method"]
    with db.connect() as conn:
        inclusive = planner.parse(COMPOUND.replace("after their", "on or after their"))
        assert planner.run(conn, dataset, inclusive)["answer"].endswith("20 patients")
        minimum = planner.parse(COMPOUND.replace("above 5.7%", "at least 5.7%"))
        assert planner.run(conn, dataset, minimum)["answer"].endswith("20 patients")
        earlier = planner.parse(COMPOUND.replace("after their", "before their"))
        assert planner.run(conn, dataset, earlier)["answer"].endswith("10 patients")
        small = planner.parse(COMPOUND.replace("5.7%", "8%"))
        assert planner.run(conn, dataset, small)["kind"] == "suppressed"

def test_first_lab_is_not_replaced_with_any_lab():
    question = COMPOUND.replace("at least one HbA1c", "their first HbA1c")
    assert planner.parse(question)["kind"] == "clarify"
