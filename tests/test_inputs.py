import csv
import uuid
from collections import defaultdict
from pathlib import Path

import pytest

from clinical_platform.pipeline import sources,process
from examples.make_sample import build


def test_source_dates_and_distinct_events(tmp_path,monkeypatch):
    monkeypatch.setenv("HMAC_KEY","test"*10)
    rows=build(tmp_path,1)
    path=tmp_path/"observations.csv"
    with path.open("a",newline="") as f:
        writer=csv.writer(f)
        base=rows["observations"][0]
        for stamp in ("2018-06-16T23:58:00-09:00","2018-06-16T23:59:00-09:00"):
            writer.writerow([stamp,*base[1:]])
        writer.writerow(["2018-02-30",*base[1:]])
        writer.writerow(base[:6]+["unsupported","numeric"])
    meds=tmp_path/"medications.csv"
    renamed=tmp_path/"prescriptions.csv"
    meds.rename(renamed)
    with renamed.open("a",newline="") as f:
        r=rows["medications"][0]
        csv.writer(f).writerow(r[:5]+["Unreviewed product"])
    records=defaultdict(list)
    def collect(batch):
        for table,new in batch.items():
            records[table].extend(new)
    result=process(sources(tmp_path,{"medications":renamed.name}),uuid.uuid4(),None,collect,2)
    assert result["observations"]["totals"]["accepted"]==4
    assert result["observations"]["reasons"]=={
        "calendar_date_normalized":2,"invalid_date":1,"unsupported_unit":1}
    assert records["observations"][-1][3].isoformat()=="2018-06-16"
    assert len(records["medications"])==3
    assert len(records["medication_ingredients"])==2
    assert result["medications"]["reasons"]["ingredient_unverified"]==1


def test_preflight_and_malformed_csv(tmp_path,monkeypatch):
    monkeypatch.setenv("HMAC_KEY","test"*10)
    build(tmp_path,1)
    obs=tmp_path/"observations.csv"
    with obs.open("a") as f:
        f.write("too,few,fields\n")
    with pytest.raises(ValueError,match="record width"):
        process(sources(tmp_path,{}),uuid.uuid4(),None,lambda b:None)
    obs.write_text("PATIENT,CODE\n")
    with pytest.raises(ValueError,match="schema"):
        sources(tmp_path,{})
    obs.unlink()
    with pytest.raises(ValueError,match="Missing input"):
        sources(tmp_path,{})
