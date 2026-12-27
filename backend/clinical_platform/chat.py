"""Bounded clinical question answering. Only reviewed SQL can produce data answers."""

import re
from uuid import UUID
from decimal import Decimal
from .intent import classify_prefix

from pydantic import BaseModel, ConfigDict, Field

from .clean import DRUGS, UNITS
from .privacy import release
from .disclosure import allowed


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=400)
    context_id: UUID | None = None
    run_id: UUID | None = None


DIAGNOSES = {
    "type 2 diabetes": "44054006",
    "type ii diabetes": "44054006",
    "hypertension": "38341003",
    "asthma": "195967001",
}
LABS = {
    "hba1c": ("4548-4", "%"),
    "a1c": ("4548-4", "%"),
    "glucose": ("2345-7", "mg/dL"),
    "total cholesterol": ("2093-3", "mg/dL"),
    "creatinine": ("2160-0", "mg/dL"),
    "bmi": ("39156-5", "kg/m2"),
    "systolic blood pressure": ("8480-6", "mm[Hg]"),
    "diastolic blood pressure": ("8462-4", "mm[Hg]"),
}
INGREDIENTS = {name for _, names in DRUGS.values() for name in names}
COMPARISONS = {
    "above": ">",
    "over": ">",
    "greater than": ">",
    "at least": ">=",
    "below": "<",
    "under": "<",
    "less than": "<",
    "at most": "<=",
    "equal to": "=",
    ">": ">",
    "<": "<",
    ">=": ">=",
    "<=": "<=",
    "=": "=",
}
UNSUPPORTED = {
    "kind": "unsupported",
    "answer": "I can’t answer that from the available clinical data and supported queries. "
    "Try a patient count, first clinical event by year, or a numeric lab result.",
}


def diagnosis(value):
    if value in DIAGNOSES:
        return DIAGNOSES[value]
    if re.fullmatch(r"snomed [0-9]{1,18}", value):
        return value.split()[1]


def lab_spec(value):
    if value in LABS:
        return LABS[value]
    if re.fullmatch(r"loinc [0-9]{1,9}-[0-9]", value):
        code = value.split()[1]
        units = UNITS.get(code, [])
        if len(units) == 1:
            return code, units[0]


def predicate(subject):
    """Full-match each supported filter. Never discard an unparsed qualifier."""
    clauses, params, sources = [], [], []
    if not subject or subject in {
        "in this dataset",
        "in the dataset",
        "in total",
        "are there",
        "are in this dataset",
        "are in the dataset",
        "do we have",
        "are there in this dataset",
    }:
        return "TRUE", [], ["patients"]
    subject = re.sub(r"^who ", "", subject)
    subject = re.sub(
        r"^(?:were |are )(?=on |taking |diagnosed with |prescribed )", "", subject
    )
    subject = re.sub(
        r"^(?:have|had|has|are diagnosed with|diagnosed with|with) ", "", subject
    )
    parts = re.split(r" and (?:who )?", subject)
    if len(parts) > 3:
        return None
    for part in parts:
        part = re.sub(r"^(?:have |had |with )", "", part)
        code = diagnosis(part)
        if code:
            clauses.append(
                "EXISTS (SELECT FROM conditions c WHERE c.dataset_id=p.dataset_id AND c.pid=p.pid AND c.code=%s)"
            )
            params.append(code)
            sources.append("conditions")
            continue
        drug = re.fullmatch(
            r"(?:took|take|used|use|started|prescribed|were prescribed|taking|on|received) (.+)",
            part,
        )
        if drug and drug[1] in INGREDIENTS:
            clauses.append("""EXISTS (SELECT FROM medications m JOIN medication_ingredients i
                USING(dataset_id,source_row) WHERE m.dataset_id=p.dataset_id AND m.pid=p.pid
                AND i.ingredient=%s)""")
            params.append(drug[1])
            sources.append("medications")
            continue
        if part.startswith("a recorded ") and (
            lab := lab_spec(part.removeprefix("a recorded "))
        ):
            clauses.append("""EXISTS (SELECT FROM observations o WHERE o.dataset_id=p.dataset_id
                AND o.pid=p.pid AND o.code=%s AND o.unit=%s AND o.numeric_value IS NOT NULL)""")
            params.extend(lab)
            sources.append("observations")
            continue
        test = re.fullmatch(
            r"(?:an? )?(.+?)\s*("
            + "|".join(COMPARISONS)
            + r")\s*(-?\d{1,9}(?:\.\d{1,8})?)\s*(%|mg/dl|kg/m2|mm\[hg\])?",
            part,
        )
        if test and (lab := lab_spec(test[1].strip())):
            if test[4] and test[4] != lab[1].lower():
                return None
            op = COMPARISONS[test[2]]
            clauses.append(f"""EXISTS (SELECT FROM observations o WHERE o.dataset_id=p.dataset_id
                AND o.pid=p.pid AND o.code=%s AND o.unit=%s AND o.numeric_value {op} %s)""")
            params.extend([*lab, Decimal(test[3])])
            sources.append("observations")
            continue
        return None
    return " AND ".join(clauses), params, ["patients", *dict.fromkeys(sources)]


def answer(conn, dataset, question, *, intent=None):
    q = " ".join(question.lower().split()).rstrip("?.!")
    if q in {"hello", "hi", "help", "what can i ask", "what data is available"}:
        return {
            "kind": "help",
            "answer": "I can count distinct patients by diagnosis, medication and lab threshold, "
            "or calculate the average of each patient’s latest numeric lab. Try “How many patients have hypertension?”",
        }
    if re.search(
        r"\b(names?|addresses|address|phone|ssn|passport|identifiers?|ids?|individual|records? for|email)\b",
        q,
    ):
        return {
            "kind": "privacy",
            "answer": "I can only share aggregate results. Individual patient details are restricted.",
        }
    if q in {
        "run the explorer study",
        "run the metformin study",
        "how many patients qualify for the metformin study",
    }:
        from .api import mandatory

        data = mandatory(dataset)
        return respond(
            data,
            "Type 2 diabetes, age 18+ at first metformin, HbA1c > 5.7% on a later date",
            ["patients", "conditions", "medications", "observations"],
        )
    avg = re.fullmatch(
        r"(?:what is |what's |show )?(?:the )?(?:average|mean) (?:latest )?(.+?)(?: (?:among|for) patients (.+))?",
        q,
    )
    if avg and (lab := lab_spec(avg[1])):
        plan = predicate(avg[2])
        if not plan:
            return UNSUPPORTED
        where, args, sources = plan
        # Use one measurement per patient. Ties use the last CSV record that day.
        group, value = conn.execute(
            f"""
            WITH latest AS (
                SELECT DISTINCT ON (o.pid) o.pid,o.numeric_value FROM observations o
                JOIN patients p USING(dataset_id,pid)
                WHERE o.dataset_id=%s AND o.code=%s AND o.unit=%s AND o.numeric_value IS NOT NULL
                AND {where} ORDER BY o.pid,o.observed DESC,o.source_row DESC
            ) SELECT array_agg(pid), round(avg(numeric_value),2) FROM latest
        """,
            (dataset, *lab, *args),
        ).fetchone()
        data = (
            release(len(group))
            if group and allowed(dataset, [group])
            else {"suppressed": True}
        )
        if not data["suppressed"]:
            data["mean"] = f"{value} {lab[1]}"
        return respond(
            data,
            f"Latest numeric result per patient · LOINC {lab[0]} · last source row breaks same-day ties",
            list(dict.fromkeys([*sources, "observations"])),
        )
    q = re.sub(r"^(?:please |can you |could you )", "", q)
    q = re.sub(r"^what's ", "what is ", q)
    match = re.fullmatch(
        r"(?:([a-z ]{1,64}?) )?(?:unique |distinct |all )?"
        r"(?:patients|people|individuals)(?: (.+))?",
        q,
    )
    if not match:
        return UNSUPPORTED
    prefix, subject = match.groups()
    if subject in {"have diabetes", "with diabetes", "had diabetes"}:
        return {
            "kind": "clarify",
            "answer": "Which diagnosis do you mean? Try type 2 diabetes or specify a SNOMED code.",
        }
    plan = predicate(subject)
    if not plan:
        return UNSUPPORTED
    mode = intent if intent is not None else classify_prefix(prefix)
    return cohort(conn, dataset, subject, mode)


def cohort(conn, dataset, subject, mode, base=None):
    """Count the SQL intersection using an independently validated reference group."""
    selected = predicate(subject)
    reference = predicate(base)
    if not selected or not reference:
        return UNSUPPORTED
    where, args, sources = selected
    universe, base_args, _ = reference
    if mode not in {"count", "percentage"}:
        return UNSUPPORTED
    members, population = conn.execute(
        f"SELECT array_agg(p.pid) FILTER (WHERE {where}),array_agg(p.pid) "
        f"FROM patients p WHERE p.dataset_id=%s AND {universe}",
        (*args, dataset, *base_args),
    ).fetchone()
    n, total = len(members or []), len(population or [])
    groups = [members or []] + ([population or []] if mode == "percentage" else [])
    data = (
        release(n)
        if (mode != "percentage" or total - n >= 10) and allowed(dataset, groups)
        else {"suppressed": True}
    )
    if mode == "percentage":
        if total - n < 10:
            data = {"suppressed": True}
        if not data["suppressed"]:
            data["percentage"] = round(100 * n / total, 2)
    detail = "Distinct patients · all recorded dates"
    if where != "TRUE":
        detail += " · " + subject
    if base:
        detail += " · denominator: patients meeting " + base
        if not data["suppressed"]:
            data["denominator"] = total
    return respond(data, detail, sources)


def respond(data, method, sources):
    if data["suppressed"]:
        return {
            "kind": "suppressed",
            "answer": "This result is hidden to protect small groups, including differences across queries. "
            "No exact count is available.",
            "method": method,
            "sources": sources,
        }
    count = f"{data['patients']:,}"
    message = (
        f"The selected dataset contains {count} distinct patients."
        if sources == ["patients"]
        else f"{count} distinct patients meet the recorded criteria."
    )
    if sources == ["patients", "medications"]:
        message = f"{count} patients have a matching prescription on record."
    if sources == ["patients", "conditions"]:
        message = f"{count} patients have the requested diagnosis on record."
    if sources == ["patients", "observations"] and "mean" not in data:
        message = f"{count} distinct patients have a matching numeric measurement."
    if "mean" in data:
        message = f"The average of each patient’s latest measurement is {data['mean']} across {count} patients."
    if "denominator" in data:
        message = f"{count} of {data['denominator']:,} patients in the reference group match ({data['percentage']}%)."
    elif "percentage" in data:
        message = f"{data['percentage']}% of all patients match ({count} patients)."
    return {
        "kind": "result",
        "answer": message,
        "method": method,
        "sources": sources,
        **data,
    }
