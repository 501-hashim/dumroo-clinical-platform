import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from functools import lru_cache
from pathlib import Path

from .privacy import token

HERE = Path(__file__).parent
UNITS = json.loads((HERE / "units.json").read_text())
DRUGS = json.loads((HERE / "catalog.json").read_text())
CODE = re.compile(r"[0-9]{1,18}(?:-[0-9]{1,3})?")
REQUIRED = {
    "patients": ("Id", "BIRTHDATE", "DEATHDATE"),
    "conditions": ("PATIENT", "CODE", "START", "STOP", "ENCOUNTER"),
    "medications": ("PATIENT", "CODE", "START", "STOP", "ENCOUNTER", "DESCRIPTION"),
    "observations": ("PATIENT", "CODE", "DATE", "VALUE", "UNITS", "TYPE", "ENCOUNTER"),
}


class Reject(ValueError):
    pass


@lru_cache(maxsize=65536)
def calendar(value):
    if not value:
        raise Reject("missing_date")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d.*)?", value):
        raise Reject("invalid_date")
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        raise Reject("invalid_date") from None


def period(start, stop):
    first = calendar(start)
    last = calendar(stop) if stop else None
    if last and last < first:
        raise Reject("reversed_dates")
    return first, last


def numeric(code, unit, value):
    if unit not in UNITS.get(code, ()):
        raise Reject("unsupported_unit")
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value.strip()):
        raise Reject("invalid_numeric")
    try:
        n = Decimal(value)
        if not n.is_finite() or len(n.as_tuple().digits) > 32 or abs(n.adjusted()) > 64:
            raise Reject("invalid_numeric")
    except InvalidOperation:
        raise Reject("invalid_numeric") from None
    if code == "10834-0" and unit == "g/L":
        with localcontext() as context:
            context.prec = 32
            return n.scaleb(-1), "g/dL"
    if code in {"6768-6", "1742-6", "1920-8"} and unit == "[iU]/L":
        return n, "U/L"
    return n, unit


def clean(table, r, index, dataset, key, births, drugs):
    reasons = []
    raw = r["Id" if table == "patients" else "PATIENT"]
    if not raw.strip():
        raise Reject("missing_patient")
    pid = token(key, "patient", raw)
    if table == "patients":
        birth, death = period(r["BIRTHDATE"], r["DEATHDATE"])
        if pid in births:
            raise Reject("conflicting_patient")
        if any(len(r[c]) > 10 for c in ("BIRTHDATE", "DEATHDATE")):
            reasons.append("calendar_date_normalized")
        births[pid] = birth
        return {table: [(dataset,pid,birth,death)]}, reasons
    if pid not in births:
        raise Reject("unknown_patient")
    code = r["CODE"]
    if not CODE.fullmatch(code) and not (table == "observations" and code in UNITS):
        raise Reject("invalid_or_missing_code")
    encounter = token(key, "encounter", r["ENCOUNTER"]) if r["ENCOUNTER"] else None
    if table in {"conditions", "medications"}:
        start, stop = period(r["START"], r["STOP"])
        if start < births[pid]:
            raise Reject("before_birth")
        out = {table: [(dataset,index,pid,start,stop,code,encounter)]}
        if table == "medications":
            entry = drugs.get(code)
            if entry and r["DESCRIPTION"].casefold().split() == entry[0].casefold().split():
                out["medication_ingredients"] = [(dataset,index,i) for i in entry[1]]
                reasons.append("ingredient_mapped")
            else:
                reasons.append("ingredient_unverified")
        if any(len(r[c]) > 10 for c in ("START", "STOP")):
            reasons.append("calendar_date_normalized")
        return out, reasons
    observed = calendar(r["DATE"])
    if observed < births[pid]:
        raise Reject("before_birth")
    value = r["VALUE"]
    if not value.strip():
        raise Reject("missing_result")
    n = unit = category = None
    if r["TYPE"] == "numeric":
        n, unit = numeric(code, r["UNITS"], value)
        if unit != r["UNITS"]:
            reasons.append("unit_normalized")
    elif r["TYPE"] in {"text", "categorical"}:
        category = token(key, "category:" + code, value)
    else:
        raise Reject("unsupported_type")
    if len(r["DATE"]) > 10:
        reasons.append("calendar_date_normalized")
    return {table: [(dataset,index,pid,observed,code,encounter,n,unit,category)]}, reasons
