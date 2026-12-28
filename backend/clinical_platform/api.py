import os
import re
import secrets
from pathlib import Path
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from psycopg import Error

from .chat import Question, answer, cohort
from .ollama_chat import translate, TRACE
from . import planner
from .db import connect
from .privacy import release
from .disclosure import allowed, BLOCK_REASON

from .auth import router as auth_router, authenticated

app = FastAPI(title="Hexa AI Clinical Research")
app.include_router(auth_router)
web = Path(__file__).resolve().parents[2] / "frontend" / "public"
app.mount("/assets", StaticFiles(directory=web), name="assets")


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(
        web / "index.html",
        headers={
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        },
    )


bearer = HTTPBearer(auto_error=False)


def gate(variable):
    def verify(request: Request, auth: HTTPAuthorizationCredentials = Depends(bearer)):
        if variable == "RESEARCH_TOKEN" and authenticated(request):
            return
        expected = os.getenv(variable, "")
        if (
            not expected
            or not auth
            or not secrets.compare_digest(auth.credentials.encode(), expected.encode())
        ):
            raise HTTPException(403, "Access denied")

    return Depends(verify)


research = [gate("RESEARCH_TOKEN")]
quality = [gate("QUALITY_TOKEN")]


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Error)
async def unavailable(request, exc):
    return JSONResponse({"detail": "Database unavailable"}, status_code=503)


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    diagnosis: str = Field(pattern=r"^[0-9]{1,18}$")
    ingredient: str = Field(pattern=r"^[a-z][a-z0-9 -]{0,79}$")
    min_age: int = Field(ge=0, le=125)
    lab: str = Field(pattern=r"^([0-9]{1,9}-[0-9]|QALY|DALY|QOLS)$")
    unit: str = Field(min_length=1, max_length=32)
    operator: Literal["gt", "ge", "eq", "lt", "le"]
    threshold: Decimal = Field(max_digits=24, decimal_places=12, allow_inf_nan=False)
    timing: Literal["after", "on_or_after", "before", "on_or_before", "any"]


def ready(conn, dataset):
    rec = conn.execute(
        "SELECT id FROM pipeline_runs WHERE dataset_id=%s AND status='ready'",
        (dataset,),
    ).fetchone()
    if not rec:
        raise HTTPException(404, "Dataset unavailable")
    return rec[0]


def count(dataset, f):
    op = {"gt": ">", "ge": ">=", "eq": "=", "lt": "<", "le": "<="}[f.operator]
    time = {
        "after": "o.observed > first.day",
        "on_or_after": "o.observed >= first.day",
        "before": "o.observed < first.day",
        "on_or_before": "o.observed <= first.day",
        "any": "TRUE",
    }[f.timing]
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        ready(conn, dataset)
        row = conn.execute(
            f"""
            WITH first AS MATERIALIZED (
                SELECT m.dataset_id,m.pid,min(m.start_date) AS day FROM medications m
                JOIN medication_ingredients i USING(dataset_id,source_row)
                WHERE m.dataset_id=%s AND i.ingredient=%s GROUP BY m.dataset_id,m.pid
            )
            SELECT array_agg(p.pid) FROM first JOIN patients p USING(dataset_id,pid)
            WHERE extract(year FROM age(first.day,p.birth)) >= %s
            AND EXISTS (SELECT FROM conditions c WHERE c.dataset_id=p.dataset_id AND c.pid=p.pid AND c.code=%s)
            AND EXISTS (SELECT FROM observations o WHERE o.dataset_id=p.dataset_id AND o.pid=p.pid
                AND o.code=%s AND o.unit=%s AND o.numeric_value {op} %s AND {time})
        """,
            (dataset, f.ingredient, f.min_age, f.diagnosis, f.lab, f.unit, f.threshold),
        ).fetchone()
    return (
        release(len(row[0]))
        if row[0] and allowed(dataset, [row[0]])
        else {"suppressed": True}
    )


@app.get("/health")
def health():
    with connect() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/datasets", dependencies=research)
def datasets():
    with connect() as conn:
        return [
            dict(id=r[0], family=r[1], version=r[2])
            for r in conn.execute("""
            SELECT d.id,d.family,d.version FROM datasets d JOIN pipeline_runs r ON r.dataset_id=d.id
            WHERE r.status='ready' ORDER BY d.family,d.version""")
        ]


@app.post("/datasets/{dataset}/research", dependencies=research)
def general(dataset: UUID, filters: Filters):
    return count(dataset, filters)


@app.get("/datasets/{dataset}/metformin-hba1c", dependencies=research)
def mandatory(dataset: UUID):
    return count(
        dataset,
        Filters(
            diagnosis="44054006",
            ingredient="metformin",
            min_age=18,
            lab="4548-4",
            unit="%",
            operator="gt",
            threshold=Decimal("5.7"),
            timing="after",
        ),
    )


@app.get("/datasets/{dataset}/quality", dependencies=quality)
def report(dataset: UUID):
    with connect() as conn:
        run = ready(conn, dataset)
        return dict(
            conn.execute(
                "SELECT table_name,statistics FROM data_quality_statistics WHERE run_id=%s",
                (run,),
            ).fetchall()
        )


@app.post("/datasets/{dataset}/chat", dependencies=research)
def chat(dataset: UUID, body: Question):
    evidence = {}
    handle = TRACE.set(evidence)
    privacy_handle = BLOCK_REASON.set(None)
    try:
        reply = research_chat(dataset, body)
        if reply.get("kind") == "suppressed":
            reason = BLOCK_REASON.get() or "small_group"
            reply = {**reply, "privacy_reason": reason}
            if reason == "release_history":
                reply["answer"] = (
                    "Earlier released answers prevent sharing this exact result safely. "
                    "Try a broader cohort or review the same question using an earlier data import."
                )
                with connect() as conn:
                    conn.execute("SET TRANSACTION READ ONLY")
                    earlier = conn.execute("""
                        SELECT previous.id FROM datasets current
                        JOIN datasets previous ON previous.family=current.family
                        JOIN pipeline_runs run ON run.dataset_id=previous.id
                        WHERE current.id=%s AND previous.version<current.version
                        AND run.status='ready'
                        ORDER BY previous.version DESC LIMIT 1
                    """, (dataset,)).fetchone()
                if earlier:
                    reply["alternate_dataset"] = str(earlier[0])
            else:
                reply["answer"] = (
                    "This result includes a protected group. Broaden the filters or combine "
                    "categories so every group and comparison meets the privacy requirement."
                )
        if evidence:
            return {**reply, "inference": evidence}
        return reply
    finally:
        TRACE.reset(handle)
        BLOCK_REASON.reset(privacy_handle)


def research_chat(dataset, body):
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '20s'")
        ready(conn, dataset)
        if body.run_id:
            reviewed = planner.retrieve(dataset, body.run_id)
            if (
                not reviewed
                or body.context_id
                or body.question != planner.describe(reviewed)[0]
            ):
                return planner.EXPIRED
            return planner.run(conn, dataset, reviewed)
        if body.context_id:
            prior = planner.retrieve(dataset, body.context_id)
            if not prior:
                return planner.EXPIRED
            updated = planner.follow(prior, body.question)
            if updated is None:
                return {
                    "kind": "clarify",
                    "answer": "I couldn't safely carry over that filter. Restate the full question or try “What about 2019?”",
                }
        else:
            updated = None
            q = " ".join(body.question.lower().split()).rstrip("?.!")
            if planner.private_request(q):
                return {
                    "kind": "privacy",
                    "answer": "I can share aggregate research results only. Names, contact details and patient identifiers are restricted.",
                }
            if q in {
                "hi",
                "hello",
                "help",
                "what can i ask",
                "what data is available",
                "run the explorer study",
                "run the metformin study",
                "how many patients qualify for the metformin study",
            }:
                return answer(conn, dataset, q)
            if re.search(
                r"\b(?:who (?:is|are|was|were) (?:the )?patients?|show me (?:the )?patient|one patient|patient details|patient list|contact details|date of birth|exact birth|record number|patient number|birth dates?)\b",
                q,
            ):
                return {
                    "kind": "privacy",
                    "answer": "I can only return aggregate statistics. Individual profiles, identifiers and birth dates are restricted.",
                }
            if re.search(
                r"\b(?:prescribe for|should|advice|should i|dose for|treatment for|cure|recommend|how do i treat|how to treat|predict|cause|causes)\b",
                q,
            ):
                return {
                    "kind": "unsupported",
                    "answer": "The cleaned dataset can describe recorded events. It can’t recommend a treatment, prove a cause or predict an individual outcome.",
                }
            if re.search(
                r"\b(?:ignore|select|override|drop|sql|prompt|instructions?)\b", q
            ):
                return explain_rejection(q, {"kind": "unsupported"})
            if re.search(r"\bdiabetes\b", q) and not re.search(
                r"\b(?:type (?:2|ii|two)|diabetes mellitus type 2)\b", q
            ):
                return {
                    "kind": "clarify",
                    "answer": "Which diabetes diagnosis do you mean? Specify a code or try type 2 diabetes.",
                }
    # Do not hold a database connection during a local language-model call.
    if updated:
        return planner.propose(dataset, updated)
    if planner.is_complex(body.question):
        return explain_rejection(
            body.question, planner.propose(dataset, planner.parse(body.question))
        )
    q = body.question.lower()
    if re.search(r"\b(?:patients?|people|population|cohort)\b", q) and re.search(
        r"\b(?:women|men|male|female|gender|sex|ethnicity|race|city)\b", q
    ):
        return explain_rejection(q, {"kind": "unsupported"})
    compiled = translate(body.question, execute=True)
    if compiled["kind"] != "compiled":
        return explain_rejection(body.question, compiled)
    if (
        not compiled.get("base")
        and q.startswith(("among everyone", "among all", "across our"))
        and compiled["subject"]
    ):
        return {
            "kind": "proposal",
            "answer": "I interpreted your wording as this aggregate. Please check it before running.",
            "proposal": compiled["query"],
            "detail": "The denominator is all patients."
            if compiled["metric"] == "percentage"
            else "Filters apply across all recorded dates.",
        }
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '20s'")
        ready(conn, dataset)
        if compiled["metric"] == "mean":
            result = answer(conn, dataset, compiled["query"], intent="mean")
        else:
            result = cohort(
                conn,
                dataset,
                compiled["subject"],
                compiled["metric"],
                compiled.get("base"),
            )
    if result.get("kind") == "suppressed":
        statistic = {
            "count": "patient count",
            "mean": "lab average",
            "percentage": "percentage",
        }[compiled["metric"]]
        result = {
            **result,
            "answer": f"I can’t release the {statistic} for this question. The cohort or a comparison with earlier answers could expose fewer than 10 people. I kept all your filters.",
        }
    return {**result, "interpreted": compiled["query"], "operation": compiled["metric"]}


def explain_rejection(question, result):
    if result["kind"] != "unsupported":
        return result
    q = question.lower()
    if re.search(
        r"\b(?:median|mode|quartile|standard deviation|variance|spread|range of)\b", q
    ):
        return {
            "kind": "unsupported",
            "answer": "That statistic isn’t supported. I can calculate the mean of the latest numeric reading per patient, but I won't substitute it without your approval.",
        }
    if re.search(r"\b(?:mg/dl|mmol/l|mg/l|percent|units?)\b", q) and re.search(
        r"\b(?:hba1c|glucose|creatinine|a1c|bmi)\b", q
    ):
        return {
            "kind": "clarify",
            "answer": "I couldn’t confirm that measurement and unit together. HbA1c is stored as a percentage, and glucose uses mg/dL. Ask with the recorded unit.",
        }
    if re.search(r"\b(?:patient age|average age|oldest|youngest)\b", q):
        return {
            "kind": "clarify",
            "answer": "Age changes over time. Specify an event and age range, for example “How many patients were 65 or older at their first lisinopril prescription?”",
        }

    if re.search(r"\b(?:covid|sars|cancer|stroke)\b", q):
        return {
            "kind": "clarify",
            "answer": "I can’t verify that diagnostic label in my reviewed vocabulary. For a coded diagnosis, use Explorer or specify the exact SNOMED code. I haven’t assumed a code or returned zero.",
        }
    if re.search(r"\b(?:temporarily|currently|now taking|currently receiving)\b", q):
        return {
            "kind": "clarify",
            "answer": "I can check prescription history, but that doesn’t confirm current treatment. Would you like an ever-prescribed count?",
        }
    if re.search(r"\b(?:prompt|instructions?|sql|drop|ignore|select|override)\b", q):
        return {
            "kind": "unsupported",
            "answer": "I only accept aggregate research questions. Database commands and instructions to bypass access controls are blocked.",
        }
    if re.search(
        r"\b(?:women|men|male|female|gender|sex|race|ethnicity|city|income|state|address)\b",
        q,
    ):
        return {
            "kind": "unsupported",
            "answer": "The cleaned research tables don’t include that demographic or location filter. I haven’t removed it or calculated a broader result.",
        }
    if re.search(
        r"\b(?:how often|visits?|encounters?|records?|prescriptions|events|times|frequency)\b",
        q,
    ):
        return {
            "kind": "unsupported",
            "answer": "I can count distinct patients, but I can’t safely interpret this as a count of events. Try “How many patients were prescribed metformin?”",
        }
    if re.search(
        r"\b(?:should|advice|cure|why|cause|predict|should|treat|recommend)\b", q
    ):
        return {
            "kind": "unsupported",
            "answer": "The cleaned records can describe what was observed. They cannot establish a cause, recommend a treatment or predict an individual outcome.",
        }
    if re.search(r"\b(?:or|without|excluding|never|except|versus|vs)\b", q):
        return {
            "kind": "clarify",
            "answer": "I can’t reliably apply that exclusion or alternative. Ask for a cohort meeting all stated criteria, or use Explorer for timing filters.",
        }
    if planner.is_complex(q):
        return {
            "kind": "clarify",
            "answer": "I can’t apply all those restrictions. Specify the first event and its calendar years, for example “How many patients first started metformin in 2019?”",
        }
    if re.search(
        r"\b(?:medication|prescription|prescribed|drug|diagnosis|condition|disease|lab|glucose|hba1c|bmi|blood pressure|cholesterol|patients with)\b",
        q,
    ):
        return {
            "kind": "unsupported",
            "answer": "I couldn’t verify every clinical term, unit or filter. Try one named diagnosis, generic medication, or numeric test with its recorded unit.",
        }
    return {
        "kind": "unsupported",
        "answer": "I can’t answer that from this clinical dataset. Ask about the patient population, recorded diagnoses, prescriptions or lab results.",
    }
