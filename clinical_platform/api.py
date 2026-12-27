import os
import secrets
from pathlib import Path
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from psycopg import Error

from .db import connect
from .privacy import release

app = FastAPI(title="Dumroo Clinical Research")
web = Path(__file__).with_name("web")
app.mount("/assets", StaticFiles(directory=web), name="assets")


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(web / "index.html", headers={
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
    })


bearer = HTTPBearer(auto_error=False)


def gate(variable):
    def verify(auth: HTTPAuthorizationCredentials = Depends(bearer)):
        expected = os.getenv(variable,"")
        if not expected or not auth or not secrets.compare_digest(auth.credentials.encode(),expected.encode()):
            raise HTTPException(403,"Access denied")
    return Depends(verify)


research = [gate("RESEARCH_TOKEN")]
quality = [gate("QUALITY_TOKEN")]


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail":"Invalid request"},status_code=422)


@app.exception_handler(Error)
async def unavailable(request, exc):
    return JSONResponse({"detail":"Database unavailable"},status_code=503)


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    diagnosis: str = Field(pattern=r"^[0-9]{1,18}$")
    ingredient: str = Field(pattern=r"^[a-z][a-z0-9 -]{0,79}$")
    min_age: int = Field(ge=0,le=125)
    lab: str = Field(pattern=r"^([0-9]{1,9}-[0-9]|QALY|DALY|QOLS)$")
    unit: str = Field(min_length=1,max_length=32)
    operator: Literal["gt","ge","eq","lt","le"]
    threshold: Decimal = Field(max_digits=24,decimal_places=12,allow_inf_nan=False)
    timing: Literal["after","on_or_after","before","on_or_before","any"]


def ready(conn, dataset):
    rec = conn.execute("SELECT id FROM pipeline_runs WHERE dataset_id=%s AND status='ready'",(dataset,)).fetchone()
    if not rec:
        raise HTTPException(404,"Dataset unavailable")
    return rec[0]


def count(dataset, f):
    op = {"gt":">","ge":">=","eq":"=","lt":"<","le":"<="}[f.operator]
    time = {"after":"o.observed > first.day","on_or_after":"o.observed >= first.day",
            "before":"o.observed < first.day","on_or_before":"o.observed <= first.day","any":"TRUE"}[f.timing]
    with connect() as conn:
        ready(conn,dataset)
        row = conn.execute(f"""
            WITH first AS MATERIALIZED (
                SELECT m.dataset_id,m.pid,min(m.start_date) AS day FROM medications m
                JOIN medication_ingredients i USING(dataset_id,source_row)
                WHERE m.dataset_id=%s AND i.ingredient=%s GROUP BY m.dataset_id,m.pid
            )
            SELECT count(*) FROM first JOIN patients p USING(dataset_id,pid)
            WHERE extract(year FROM age(first.day,p.birth)) >= %s
            AND EXISTS (SELECT FROM conditions c WHERE c.dataset_id=p.dataset_id AND c.pid=p.pid AND c.code=%s)
            AND EXISTS (SELECT FROM observations o WHERE o.dataset_id=p.dataset_id AND o.pid=p.pid
                AND o.code=%s AND o.unit=%s AND o.numeric_value {op} %s AND {time})
        """,(dataset,f.ingredient,f.min_age,f.diagnosis,f.lab,f.unit,f.threshold)).fetchone()
    return release(row[0])


@app.get("/health")
def health():
    with connect() as conn:
        conn.execute("SELECT 1")
    return {"status":"ok"}


@app.get("/datasets",dependencies=research)
def datasets():
    with connect() as conn:
        return [dict(id=r[0],family=r[1],version=r[2]) for r in conn.execute("""
            SELECT d.id,d.family,d.version FROM datasets d JOIN pipeline_runs r ON r.dataset_id=d.id
            WHERE r.status='ready' ORDER BY d.family,d.version""")]


@app.post("/datasets/{dataset}/research",dependencies=research)
def general(dataset: UUID, filters: Filters):
    return count(dataset,filters)


@app.get("/datasets/{dataset}/metformin-hba1c",dependencies=research)
def mandatory(dataset: UUID):
    return count(dataset,Filters(diagnosis="44054006",ingredient="metformin",min_age=18,
        lab="4548-4",unit="%",operator="gt",threshold=Decimal("5.7"),timing="after"))


@app.get("/datasets/{dataset}/quality",dependencies=quality)
def report(dataset: UUID):
    with connect() as conn:
        run = ready(conn,dataset)
        return dict(conn.execute("SELECT table_name,statistics FROM data_quality_statistics WHERE run_id=%s",(run,)).fetchall())
