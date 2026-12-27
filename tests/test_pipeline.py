import csv
import uuid
from datetime import date
from decimal import Decimal

import pytest

from clinical_platform.clean import calendar, numeric, Reject
from clinical_platform.pipeline import sources, process
from clinical_platform.privacy import release, token
from examples.make_sample import build


def test_dates_units_and_privacy():
    assert calendar("2020-02-29T23:50:00-08:00") == date(2020,2,29)
    with pytest.raises(Reject): calendar("2023-02-29")
    with pytest.raises(Reject): numeric("4548-4","mg/dL","6")
    with pytest.raises(Reject): numeric("4548-4","%","NaN")
    assert numeric("10834-0","g/L","12") == (Decimal("1.2"),"g/dL")
    with pytest.raises(Reject): numeric("4548-4","%","1_2")
    key = b"synthetic"
    assert token(key,"patient","abc") == token(key,"patient","abc")
    assert token(key,"patient","abc") != token(key,"encounter","abc")
    assert release(0) == release(9) == {"suppressed":True}
    assert release(10)["patients"] == 10


def test_profile_and_audit(tmp_path,monkeypatch):
    monkeypatch.setenv("HMAC_KEY","x"*40)
    rows = build(tmp_path,1)
    r = rows["observations"][0]
    with (tmp_path/"observations.csv").open("a",newline="") as f:
        writer = csv.writer(f)
        writer.writerows([r,[r[0],"unknown",*r[2:]],r[:5]+["",*r[6:]],
                          r[:5]+["positive","","text"]])
    (tmp_path/"patients.csv").rename(tmp_path/"patients(2).csv")
    audited = []
    def emit(batch):
        audited.extend(batch["audit_logs"])
    report = process(sources(tmp_path,{}),uuid.uuid4(),None,emit,chunk_size=1)
    obs = report["observations"]
    assert obs["totals"] == {"rows":6,"accepted":3,"removed":3}
    assert obs["reasons"] == {"duplicate":1,"missing_result":1,"unknown_patient":1}
    assert len([a for a in audited if a[1]=="observations"]) == 3
    assert rows["patients"][0][0] not in str((audited,report))
    assert report["patients"]["missing"]["DEATHDATE"] == 1
