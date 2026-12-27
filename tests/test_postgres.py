import csv
import os
import uuid
import asyncio

import httpx
import psycopg
from psycopg import sql
import pytest

from clinical_platform import db
from clinical_platform.api import app, mandatory
from examples.make_sample import build


@pytest.fixture
def database(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to enable PostgreSQL integration")
    schema = "test_" + uuid.uuid4().hex
    with psycopg.connect(url,autocommit=True) as c:
        c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        monkeypatch.setenv("DATABASE_URL",psycopg.conninfo.make_conninfo(url,options="-c search_path="+schema))
        monkeypatch.setenv("HMAC_KEY","synthetic"*6)
        monkeypatch.setenv("RESEARCH_TOKEN","test-token")
        try:
            yield
        finally:
            c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_boundaries_and_isolation(database,tmp_path):
    rows = build(tmp_path,13)
    excluded = [r[0] for r in rows["patients"][-3:]]
    for r in rows["observations"]:
        if r[1]==excluded[0]: r[5]="5.7"
        if r[1]==excluded[1]: r[0]="2018-06-15T23:59:00-07:00"
    rows["patients"][-1][1]="2000-06-16"
    for t in ("patients","observations"):
        path=tmp_path/(t+".csv")
        header=path.read_text().splitlines()[0].split(",")
        with path.open("w",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows[t])
    first=db.ingest(tmp_path,{},"trial")[0]
    assert mandatory(first)=={"suppressed":False,"patients":10}
    build(tmp_path,9)
    second=db.ingest(tmp_path,{},"trial")[0]
    assert mandatory(second)=={"suppressed":True}
    assert mandatory(first)["patients"]==10

    async def requests():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
            assert (await client.get("/datasets")).status_code==403
            client.headers["Authorization"]="Bearer test-token"
            assert (await client.get(f"/datasets/{second}/metformin-hba1c")).json()=={"suppressed":True}
            assert (await client.get(f"/datasets/{first}/quality")).status_code==403
            body=dict(diagnosis="44054006",ingredient="metformin",min_age=18,lab="4548-4",unit="%",
                      operator="gt",threshold=5.7,timing="after")
            url=f"/datasets/{first}/research"
            assert (await client.post(url,json=body)).json()["patients"]==10
            body["ingredient"]="x' OR TRUE --"
            assert (await client.post(url,json=body)).status_code==422
    asyncio.run(requests())


def test_rollback(database,tmp_path,monkeypatch):
    build(tmp_path,2)
    def fail(paths,run,dataset,emit):
        emit({"patients":[(dataset,"synthetic","2000-01-01",None)]})
        raise RuntimeError()
    monkeypatch.setattr(db,"process",fail)
    with pytest.raises(RuntimeError):
        db.ingest(tmp_path,{},"failure")
    with db.connect() as c:
        assert c.execute("SELECT count(*) FROM patients").fetchone()==(0,)
        assert c.execute("SELECT status FROM pipeline_runs").fetchone()==("failed",)
