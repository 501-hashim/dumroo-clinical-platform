"""Validated, reviewable plans for event-anchored clinical analyses."""

import os
import re
from datetime import date
from decimal import Decimal
from threading import Lock
from time import monotonic
from uuid import uuid4

from .chat import DIAGNOSES, LABS, INGREDIENTS, UNSUPPORTED
from .chat import diagnosis, lab_spec, COMPARISONS
from .disclosure import allowed
from .ollama_chat import ALIASES, request_json

HIDDEN = {
    "kind": "suppressed",
    "answer": "I withheld this analysis because a group or its difference from earlier results could expose fewer than 10 people. Try a wider cohort.",
}
MAPPING = {
    **{d: ("diagnosis", d) for d in DIAGNOSES},
    **{d: ("medication", d) for d in INGREDIENTS},
    **{d: ("lab", d) for d in LABS},
}
MAPPING.update(
    {alias: MAPPING[name] for alias, name in ALIASES.items() if name in MAPPING}
)
TERM = re.compile(
    r"\b(?:" + "|".join(map(re.escape, sorted(MAPPING, key=len, reverse=True))) + r")\b"
)
OPERATIONS = ["count", "mean", "decrease", "increase", "mean_change", "unsupported"]
GROUPS = ["none", "year", "age"]
ANCHORS = ["medication", "diagnosis", "lab"]
SAFE = set(
    """a an the this that in across for per on of our my these all total dataset data cohort
sample during from to through between and out how many count unique distinct patients people
persons participants individuals those who with have had has among were are was is did started
start starting began begin beginning prescribed received prescription first initial taking took
initiated initiation their at when time date medication diagnosis diagnosed recorded record
lab latest test measurement measurements reading result numeric value level levels mean average
show give tell me us what please can could would you find number calculate determine break down
by split grouped group breakdown each year yearly calendar trend annual annually age ages bands
band groups brackets decades decade adult adults aged older younger bands aged than under over least above
or more years old before after baseline follow up within days day months month last change
changed decrease decreased lower drop dropped fall fell reduction decline declined increase
increased higher rose rise improved improve compared difference compare later earlier near
around closest prior following same as window pre post index only ever condition drug
there whose most recent with at earliest how much did go down went up go for during
into get have also had on new starts began starting their compared versus relative
people treatment show report for see want i like know using medication condition lab they""".split()
)
REJECT = re.compile(
    r"\b(?:names?|ids?|identifiers?|patient id|email|phone|address|individual|records for|"
    r"never|without|not|except|exclude|excluding|predict|causes?|why|should|advice|"
    r"sql|ignore|instructions?|women|men|female|male|currently|today|since|mortality)\b"
)
CLARIFY = {
    "kind": "clarify",
    "answer": "Please specify the measurement windows. For example, use the last HbA1c "
    "within 90 days before first metformin and the reading closest to 6 months later within 30 days. "
    "Use both windows to compare the same patients.",
}
EXPIRED = {
    "kind": "clarify",
    "answer": "This analysis expired or belongs to a different dataset. Ask the full question again.",
}


def private_request(text):
    return bool(
        re.search(
            r"\b(?:names?|ids?|identifiers?|passport|ssn|addresses|address|email|phone|individual|each patient)\b",
            text,
            re.I,
        )
    )


def is_complex(text):
    return bool(
        re.search(
            r"\b(?:19\d\d|20\d\d|first|anchor|bands?|aged|older|age|younger|"
            r"by year|yearly|annually|started|earliest|baseline|after|before|follow.up|"
            r"later|increase|decrease|change|adults?|months?|days?)\b",
            text.lower(),
        )
    )


DRAFTS = {}
LOCK = Lock()


def store(dataset, plan):
    now = monotonic()
    with LOCK:
        for key in list(DRAFTS):
            if DRAFTS[key][0] <= now:
                del DRAFTS[key]
        if len(DRAFTS) >= 512:
            DRAFTS.pop(next(iter(DRAFTS)))
        key = str(uuid4())
        DRAFTS[key] = now + 1800, dataset, plan.copy()
        return key


def retrieve(dataset, key):
    with LOCK:
        entry = DRAFTS.get(str(key))
        if entry and entry[1] == dataset and entry[0] > monotonic():
            return entry[2].copy()


def interpret(masked):
    fields = {"measure": OPERATIONS, "group": GROUPS, "anchor": ANCHORS + ["none"]}
    schema = {
        "type": "object",
        "properties": {k: {"type": "string", "enum": v} for k, v in fields.items()},
        "required": list(fields),
        "additionalProperties": False,
    }
    message = (
        "Plan a clinical aggregate from placeholders. Output JSON. Anchor is the first event, "
        "prefer medication if mentioned, otherwise diagnosis, otherwise lab. "
        "measure=count for number of people, mean for average lab, decrease for number with lower lab, "
        "increase for number with higher lab, mean_change for average paired difference, unsupported for other. "
        "group=year for annual breakdown, age for age bands, none otherwise. No SQL."
    )
    message += (
        " IMPORTANT: group=none by default. A date range or age restriction is a FILTER ONLY. "
        "Examples: how many started medication calendar -> count,none,medication. "
        "average first lab calendar -> mean,none,lab. "
        "age at first medication for patients aged -> count,none,medication. "
        "how many had lower lab after medication -> decrease,none,medication. "
        "by year -> year. by age bands -> age. "
        "For combined filters, the anchor is the event named after first, started or began. "
        "When first medication is specified, use medication as the anchor and diagnoses as cohort conditions. "
        "A lab threshold checks for qualifying readings. "
        "Example: how many patients aged when they started medication with diagnosis had lab threshold "
        "first medication event timing -> count,none,medication. "
        "Example: count patients with lab threshold before first diagnosis -> count,none,diagnosis. "
        "Return only the requested keys."
    )
    plan = request_json(message, masked, schema, 80)
    if (
        not isinstance(plan, dict)
        or plan.keys() != fields.keys()
        or any(plan[k] not in v for k, v in fields.items())
    ):
        raise ValueError("Invalid plan")
    return plan


def clarify_windows(filters, stem):
    """Generate an editable question from the user's terms, without inventing missing outcomes."""
    if not {"lab", "medication"} <= filters.keys():
        return CLARIFY
    if re.search(
        r"\b(?:years?|weeks?|except|prior diagnosis|over|under|during|threshold)\b",
        stem,
    ):
        return CLARIFY
    lab = filters["lab"]
    medication = filters["medication"]
    months = re.search(r"\b(\d{1,2}) months? (?:later|after|following)\b", stem)
    target = int(months[1]) if months else 6
    if not 1 <= target <= 36:
        return UNSUPPORTED
    return {
        "kind": "clarify",
        "answer": (
            f"Which baseline and follow-up readings should I use for {lab}? "
            f"For example: last result within 90 days before first {medication}, "
            f"then the result closest to {target} months later within 30 days. "
            "Restate the full question with both windows. I haven’t run a comparison."
        ),
    }


def parse(text):
    q = " ".join(text.lower().replace("follow-up", "follow up").split()).rstrip("?.!")
    q = re.sub(
        r"\b(?:in|from|during) ((?:19|20)\d\d)\s*[-–]\s*((?:19|20)\d\d)\b",
        r"between \1 and \2",
        q,
    )
    q = re.sub(r"\b(?:aged? )?(\d{1,3})\+", r"aged \1 and older", q)
    q = re.sub(
        r"\b(?:aged? )?(\d{1,3}) (?:and|or) (?:older|above|over)\b", r"aged \1 and older", q
    )
    q = re.sub(r"\baged? (\d{1,3})[-–](\d{1,3})\b", r"aged \1 to \2", q)
    q = q.replace("aged aged ", "aged ").replace("at the time of their", "at their")
    q = re.sub(r"\b(?:at least one|one or more) (?:recorded )?", "", q)
    q = q.replace("≥", ">=").replace("≤", "<=")
    if REJECT.search(q) or re.search(r"[^a-z0-9 ,.%/<>=\[\]\-]", q):
        return UNSUPPORTED
    found = {}

    def mask(match):
        kind, value = MAPPING[match[0]]
        found.setdefault(kind, set()).add(value)
        return " " + kind + " "

    def mask_code(match):
        phrase = match[0]
        kind = (
            "diagnosis"
            if diagnosis(phrase)
            else "lab"
            if lab_spec(phrase)
            else "unknown"
        )
        found.setdefault(kind, set()).add(phrase)
        return " " + kind + " "

    q = re.sub(r"\b(?:loinc \d{1,9}-\d|snomed \d{1,18})\b", mask_code, q)
    if "unknown" in found:
        return UNSUPPORTED
    stem = " ".join(TERM.sub(mask, q).split()).replace(" or older", " and older")
    if re.search(
        r"\b(?:versus|vs|instead|each patient|different|respectively|separate|recent|latest|most recent)\b",
        stem,
    ):
        return UNSUPPORTED
    if not found or re.search(
        r"\b(?:under|over|more than|less than|at least|at most|younger than|older than) (?:lab|medication|diagnosis)\b",
        stem,
    ):
        return UNSUPPORTED
    if any(len(v) != 1 for v in found.values()):
        return UNSUPPORTED
    filters = {k: next(iter(v)) for k, v in found.items()}
    if "diagnosis" in filters and filters["diagnosis"] == "type ii diabetes":
        filters["diagnosis"] = "type 2 diabetes"
    anchor = next(k for k in ANCHORS if k in filters)
    threshold = None
    if "lab" in filters:
        comparison_pattern = "|".join(
            map(re.escape, sorted(COMPARISONS, key=len, reverse=True))
        )
        limit = re.search(
            r"\blab (?:result |reading |value |was |is )?("
            + comparison_pattern
            + r")\s*(-?\d{1,9}(?:\.\d{1,8})?)(?:\s*(%|mg/dl|kg/m2|mm\[hg\]))?(?![\d.])",
            stem,
        )
        if limit:
            unit = lab_spec(filters["lab"])[1]
            if limit[3] and limit[3] != unit.lower():
                return UNSUPPORTED
            threshold = (COMPARISONS[limit[1]], Decimal(limit[2]))
            stem = " ".join(
                (
                    stem[: limit.start()] + " lab threshold " + stem[limit.end() :]
                ).split()
            )
        if re.search(
            r"\b(?:under|above|over|below|least|most|at most|than|allowing)\b", stem
        ) and not re.search(r"(?:at least|over|under|younger than) \d+", stem):
            return UNSUPPORTED
    lab_timing = None
    if anchor != "lab" and threshold:
        if re.search(r"\b(?:first|initial|earliest) (?:numeric |recorded )?lab\b", stem):
            return {
                "kind": "clarify",
                "answer": "Do you mean any qualifying lab result, or the first lab result? This analysis supports at least one qualifying reading relative to the first prescription or diagnosis.",
            }
        event = anchor
        timing = re.search(
            r"\b(on or after|on or before|after|before) (?:the |their )?"
            r"(?:first|initial|earliest) (?:recorded )?" + event
            + r"(?: date| dose| prescription| result| diagnosis)?\b",
            stem,
        )
        if timing:
            lab_timing = {
                "after": "after",
                "before": "before",
                "on or after": "on_or_after",
                "on or before": "on_or_before",
            }[timing[1]]
            stem = stem[:timing.start()] + f" first {event} event timing " + stem[timing.end():]
        elif re.search(r"\b(after|before|following|prior|later)\b", stem):
            return {
                "kind": "clarify",
                "answer": "Which event should the lab result be measured against? "
                "Specify before or after the first prescription or diagnosis.",
            }
        else:
            lab_timing = "any"
    group_age = bool(
        re.search(
            r"\bage (?:bands?|groups?|brackets?|decades?)\b|\bby decade of age\b", stem
        )
    )
    group_year = bool(
        re.search(
            r"\b(?:by|per|each|for every) (?:calendar )?year\b|\b(?:annual|yearly|annually)\b",
            stem,
        )
    )
    if "years old" in stem and not re.search(
        r"\b(?:aged?|at least|under|younger than|over) \d{1,3}\b", stem
    ):
        return UNSUPPORTED
    if group_year and group_age:
        return UNSUPPORTED
    group = "year" if group_year else "age" if group_age else "none"
    mean = bool(re.search(r"\b(?:average|mean)\b", stem))
    lower = bool(
        re.search(
            r"\b(?:decrease|decreased|lower|drop|dropped|fell|fall|reduction|declined|decline)\b",
            stem,
        )
    )
    higher = bool(re.search(r"\b(?:increased|increase|higher|rose|rise)\b", stem))
    comparison = bool(
        re.search(
            r"\b(?:before|after|change|changed|baseline|follow up|later|prior|versus|compared|difference)\b",
            stem,
        )
    )
    if "improved" in stem or "improve" in stem or (higher and lower):
        return {
            "kind": "clarify",
            "answer": "Which outcome should I measure? Specify a lower or higher lab result, or the mean change.",
        }
    if threshold and (mean or stem.count("threshold") != 1):
        return UNSUPPORTED
    if mean and re.search(r"\b(count|how many|total|number of)\b", stem):
        return UNSUPPORTED
    if mean and "change" not in stem and "difference" not in stem and comparison:
        return clarify_windows(filters, stem)
    if not mean and not re.search(
        r"\b(?:how many|number|count|total|breakdown|break down)\b", stem
    ):
        return UNSUPPORTED
    if re.search(r"\bor\b", stem) and not re.search(r"\bor (?:older|more)\b", stem):
        return UNSUPPORTED
    if (
        comparison
        and "lab" in filters
        and anchor != "lab"
        and ("before" not in stem or "months" not in stem)
    ):
        return clarify_windows(filters, stem)
    if not re.search(
        r"\b(?:first|initial|earliest|started|began|initiated|starting|start|starts|initiation)\b",
        stem,
    ):
        return {
            "kind": "clarify",
            "answer": "Which date should define the cohort? Specify the first prescription, first recorded diagnosis or first numeric lab.",
        }
    if (
        "diagnosis" in filters
        and anchor == "medication"
        and re.search(
            r"\b(first diagnosis|first diagnosed|diagnosed at|when diagnosed|when diagnosis|at diagnosis|prior diagnosis|diagnosis prior)\b",
            stem,
        )
    ):
        return UNSUPPORTED
    if (
        anchor == "medication"
        and "diagnosis" in filters
        and re.search(
            r"\b(?:diagnosed in|diagnosis in|diagnosed between|diagnosis from|diagnosis during|diagnosis between|diagnosed from)\b",
            stem,
        )
    ):
        return UNSUPPORTED
    if anchor == "medication" and not re.search(
        r"(?:first|started|start|began|starting|initiated|initial|earliest|initiation of|first prescribed|first recorded|first prescription of|first prescription for|first dose of) (?:taking |on |of |the )?medication\b|\bmedication (?:start|starts|initiation|prescription)\b",
        stem,
    ):
        return UNSUPPORTED
    if anchor == "diagnosis" and "lab" in filters and not comparison and not lab_timing:
        return UNSUPPORTED
    if anchor == "diagnosis" and not re.search(
        r"(?:first|initial|earliest) (?:recorded |diagnosed with |diagnosis of )?diagnosis\b|\bdiagnosis (?:diagnosis|first recorded)\b",
        stem,
    ):
        return UNSUPPORTED
    if anchor == "lab" and not re.search(
        r"(?:first|earliest|initial) (?:numeric |recorded )?lab\b", stem
    ):
        return UNSUPPORTED
    if (
        re.search(r"\bdiagnosis\b", stem)
        and anchor != "diagnosis"
        and re.search(
            r"\b(?:prior|diagnosed before|diagnosis before|diagnosis after|diagnosed after|first diagnosis)\b",
            stem,
        )
    ):
        return UNSUPPORTED
    years = re.search(
        r"\b(?:in|during|between|from) ((?:19|20)\d{2})(?:\s*(?:to|through|and|-)\s*((?:19|20)\d{2}))?\b",
        stem,
    )
    lo = hi = None
    if years:
        if re.search(r"\b(from|between|in|during)\s*$", stem[: years.start()]):
            return UNSUPPORTED
        lo, hi = int(years[1]), int(years[2] or years[1])
        if (years[0].startswith(("between ", "from ")) and not years[2]) or lo > hi:
            return UNSUPPORTED
        stem = stem[: years.start()] + " calendar " + stem[years.end() :]
    floor, ceiling = (18 if re.search(r"\badults?\b", stem) else 0), None
    ages = re.search(
        r"\b(?:aged? |at least |under |younger than |over )(\d{1,3})(?: (?:to|through) (\d{1,3})| or older| and older)?\b",
        stem,
    )
    if ages:
        if " or more" in stem or " and under" in stem:
            return UNSUPPORTED
        age = int(ages[1])
        if ages[0].startswith(("under ", "younger ")):
            ceiling = age - 1
        elif ages[2]:
            floor, ceiling = age, int(ages[2])
        elif ages[0].startswith(("over ", "at least ")) or ages[0].endswith("older"):
            floor = age + int(ages[0].startswith("over "))
        else:
            floor = ceiling = age
        if (
            (re.search(r"\badults?\b", stem) and floor < 18)
            or floor > 125
            or (ceiling is not None and not floor <= ceiling <= 125)
        ):
            return UNSUPPORTED
        stem = stem[: ages.start()] + " aged " + stem[ages.end() :]
    windows = None
    if comparison or lower or higher:
        if "lab" not in filters or anchor == "lab":
            return UNSUPPORTED
        pre = re.search(r"\b(\d{1,3}) days? (?:before|prior to)\b", stem)
        months = re.search(r"\b(\d{1,2}) months? (?:after|later|following)\b", stem)
        tolerance = re.search(
            r"(?:within |window of |allowing )(\d{1,3}) days?\b(?! before| prior)", stem
        )
        if not pre or not months or not tolerance or not (lower or higher or mean):
            return clarify_windows(filters, stem)
        windows = [int(pre[1]), int(months[1]), int(tolerance[1])]
        if not (
            1 <= windows[0] <= 365 and 1 <= windows[1] <= 36 and 1 <= windows[2] <= 90
        ):
            return UNSUPPORTED
        stem = re.sub(r"\d+", "window", stem)
        if len(re.findall(r"\bwindow\b", stem.replace("window of", "of"))) != 3:
            return UNSUPPORTED
    if windows and (
        "last" not in stem or not re.search(r"\b(closest|nearest)\b", stem)
    ):
        return clarify_windows(filters, stem)
    if not windows and re.search(
        r"\b(?:last|closest|nearest|same|prior|previous|increased|change|changed|dropped|higher|lower|reduced)\b",
        stem,
    ):
        return UNSUPPORTED
    if not windows and re.search(
        r"\b(days?|months?|follow up|baseline|within)\b", stem
    ):
        return UNSUPPORTED
    if "lab" in filters and not windows and anchor != "lab" and not lab_timing:
        return UNSUPPORTED
    if mean and (
        "lab" not in filters or (not windows and anchor != "lab") or lower or higher
    ):
        return UNSUPPORTED
    if re.search(r"\b(latest|most recent)\b", stem) and not windows:
        return UNSUPPORTED
    if re.search(r"\b(age|aged|adults?|older|under|younger|over)\b", stem) and not (
        ages or group_age or floor
    ):
        return UNSUPPORTED
    if re.search(
        r"\b(?:at least|under|younger than|over|older than|more than|younger|or more)\b",
        stem,
    ):
        return UNSUPPORTED
    if " and older" in stem and not ages:
        return UNSUPPORTED
    if re.search(r"\b(?:pre|post|before|later|earlier|after)\b", stem) and not windows:
        return UNSUPPORTED
    stem = " ".join(stem.replace(",", " ").split())
    if (
        set(stem.split())
        - SAFE
        - {"threshold", "calendar", "window", "allowing", "prescription", "dose", "event", "timing"}
    ):
        return UNSUPPORTED
    measure = (
        "mean_change"
        if windows and mean
        else "decrease"
        if lower
        else "increase"
        if higher
        else "mean"
        if mean
        else "count"
    )
    return dict(
        anchor=anchor,
        measure=measure,
        group=group,
        filters=filters,
        start=lo,
        end=hi,
        minimum=floor,
        maximum=ceiling,
        threshold=threshold,
        windows=windows,
        lab_timing=lab_timing,
        stem=stem,
    )


def describe(plan):
    filters = plan["filters"]
    name = filters[plan["anchor"]]
    if plan["anchor"] == "lab":
        name += f" (LOINC {lab_spec(name)[0]}, {lab_spec(name)[1]})"
    event = {
        "medication": f"first recorded prescription for {name}",
        "diagnosis": f"first recorded diagnosis of {name}",
        "lab": f"first numeric {name} result",
    }[plan["anchor"]]
    method = [event[0].upper() + event[1:]]
    if plan.get("threshold"):
        op, value = plan["threshold"]
        if plan.get("lab_timing"):
            timing = {
                "after": "strictly after",
                "before": "strictly before",
                "on_or_after": "on or after",
                "on_or_before": "on or before",
                "any": "at any date relative to",
            }[plan["lab_timing"]]
            method.append(
                f"At least one numeric {filters['lab']} result {op} {value} "
                f"{lab_spec(filters['lab'])[1]} {timing} that event; each patient counted once"
            )
        else:
            method.append(
                f"First numeric result {op} {value} {lab_spec(filters['lab'])[1]}"
            )
    if plan["start"]:
        method.append(f"Calendar years {plan['start']}–{plan['end']} inclusive")
    if plan["minimum"] or plan["maximum"] is not None:
        upper = plan["maximum"]
        ages = (
            f"{plan['minimum']}–{upper}" if upper is not None else f"{plan['minimum']}+"
        )
        method.append(f"Age at that event: {ages} completed years")
    if plan["anchor"] != "diagnosis" and "diagnosis" in filters:
        method.append("Recorded diagnosis at any date: " + filters["diagnosis"])
    if plan["windows"]:
        pre, months, tolerance = plan["windows"]
        method.append(
            f"{filters['lab']}: last result 1–{pre} days before, then nearest to {months} months later "
            f"within ±{tolerance} days, strictly after the event. Only patients with both readings qualify."
        )
    if plan["group"] != "none":
        method.append(
            "Grouped by "
            + ("10-year age band" if plan["group"] == "age" else "calendar year")
            + " at that event"
        )
    measure = {
        "count": "Count distinct patients",
        "mean": "Average first numeric result",
        "decrease": "Count patients whose result fell",
        "increase": "Count patients whose result rose",
        "mean_change": "Average paired change (follow-up minus baseline)",
    }[plan["measure"]]
    return measure, " · ".join(method)


def propose(dataset, plan):
    if "kind" in plan:
        return plan
    try:
        model = interpret(plan["stem"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {
            "kind": "unavailable",
            "answer": "I couldn't verify the research plan with local Ollama. "
            "No analysis was run. Retry or use Explorer.",
        }
    if any(model.get(field) != plan[field] for field in ("anchor", "measure", "group")):
        return {
            "kind": "clarify",
            "answer": "The interpretation disagrees with the filters. "
            "Specify the statistic, first clinical event and grouping in one question.",
        }
    metric, detail = describe(plan)
    return {
        "kind": "review",
        "model": os.getenv("OLLAMA_MODEL", "qwen3:4b"),
        "answer": "Review this analysis before running it.",
        "proposal": metric,
        "detail": detail,
        "plan_id": store(dataset, plan),
    }


def compile_query(dataset, plan):
    """Bind every clinical value. SQL fragments only come from these server templates."""
    filters = plan["filters"]
    anchor = plan["anchor"]
    args = {
        "dataset": dataset,
        "min_age": plan["minimum"],
        "max_age": plan["maximum"] or 0,
    }
    sources = ["patients"]
    if anchor == "medication":
        events = """SELECT m.pid,m.start_date AS day,NULL::numeric AS value
            FROM medications m JOIN medication_ingredients i USING(dataset_id,source_row)
            WHERE m.dataset_id=%(dataset)s AND i.ingredient=%(ingredient)s"""
        args["ingredient"] = filters["medication"]
        sources += ["medications", "medication_ingredients"]
    elif anchor == "diagnosis":
        events = """SELECT pid,start_date AS day,NULL::numeric AS value FROM conditions
            WHERE dataset_id=%(dataset)s AND code=%(diagnosis)s"""
    else:
        events = """SELECT DISTINCT ON (pid) pid,observed AS day,numeric_value AS value FROM observations
            WHERE dataset_id=%(dataset)s AND code=%(lab)s AND unit=%(unit)s AND numeric_value IS NOT NULL
            ORDER BY pid,observed,source_row DESC"""
    if "lab" in filters:
        args["lab"], args["unit"] = lab_spec(filters["lab"])
        sources.append("observations")
    restrictions = ["a.years >= %(min_age)s"]
    if plan.get("threshold"):
        op, args["threshold"] = plan["threshold"]
        if op not in COMPARISONS.values():
            raise ValueError("Unsupported comparison")
        if plan.get("lab_timing"):
            timing = {
                "after": "o.observed > a.day",
                "before": "o.observed < a.day",
                "on_or_after": "o.observed >= a.day",
                "on_or_before": "o.observed <= a.day",
                "any": "TRUE",
            }[plan["lab_timing"]]
            restrictions.append(f"""EXISTS (
                SELECT FROM observations o WHERE o.dataset_id=%(dataset)s AND o.pid=a.pid
                AND o.code=%(lab)s AND o.unit=%(unit)s AND o.numeric_value {op} %(threshold)s
                AND {timing})""")
        else:
            restrictions.append(f"a.value {op} %(threshold)s")
    if plan["maximum"] is not None:
        restrictions.append("a.years <= %(max_age)s")
    if plan["start"]:
        args.update(lo=date(plan["start"], 1, 1), hi=date(plan["end"] + 1, 1, 1))
        restrictions.append("a.day >= %(lo)s AND a.day < %(hi)s")
    if "diagnosis" in filters:
        sources.append("conditions")
        args["diagnosis"] = diagnosis(filters["diagnosis"])
        if anchor != "diagnosis":
            restrictions.append("""EXISTS (SELECT FROM conditions c WHERE c.dataset_id=%(dataset)s
                AND c.pid=a.pid AND c.code=%(diagnosis)s)""")
    ctes = [
        f"events AS ({events})",
        """first_event AS (
        SELECT pid,min(day) AS day,max(value) AS value FROM events GROUP BY pid
    )""",
        """anchored AS (
        SELECT f.*,extract(year FROM age(f.day,p.birth))::integer AS years
        FROM first_event f JOIN patients p ON p.pid=f.pid AND p.dataset_id=%(dataset)s
    )""",
        "cohort AS MATERIALIZED (SELECT a.* FROM anchored a WHERE "
        + " AND ".join(restrictions)
        + ")",
    ]
    relation = "cohort"
    if plan["windows"]:
        args["pre"], args["months"], args["delta"] = plan["windows"]
        ctes.append("""paired AS (
            SELECT a.pid,a.day,a.years,post.v-pre.v AS value
            FROM cohort a
            CROSS JOIN LATERAL (
                SELECT numeric_value AS v FROM observations
                WHERE dataset_id=%(dataset)s AND pid=a.pid AND code=%(lab)s AND unit=%(unit)s
                  AND numeric_value IS NOT NULL AND observed BETWEEN a.day-%(pre)s AND a.day-1
                ORDER BY observed DESC,source_row DESC LIMIT 1
            ) pre
            CROSS JOIN LATERAL (
                SELECT numeric_value AS v FROM observations
                WHERE dataset_id=%(dataset)s AND pid=a.pid AND code=%(lab)s AND unit=%(unit)s
                  AND numeric_value IS NOT NULL AND observed>a.day
                  AND abs(observed-(a.day+make_interval(months=>%(months)s))::date)<=%(delta)s
                ORDER BY abs(observed-(a.day+make_interval(months=>%(months)s))::date),
                         observed,source_row DESC LIMIT 1
            ) post
        )""")
        relation = "paired"
    bucket = {
        "year": "extract(year FROM day)::integer",
        "age": "(years/10)*10",
        "none": "0::integer",
    }[plan["group"]]
    match = {"decrease": "value<0", "increase": "value>0"}.get(plan["measure"], "TRUE")
    statement = (
        "WITH "
        + ",\n".join(ctes)
        + f"""
        SELECT {bucket} AS band,array_agg(pid),array_agg(pid) FILTER (WHERE {match}),round(avg(value),2)
        FROM {relation} GROUP BY 1 ORDER BY 1"""
    )
    return statement, args, sources


def run(conn, dataset, plan):
    sql, args, sources = compile_query(dataset, plan)
    rows = conn.execute(sql, args).fetchall()
    paired = plan["measure"] in {"decrease", "increase"}
    cells = []
    for _, members, matched, _ in rows:
        cells.append(members)
        if paired:
            cells.extend([matched or [], set(members) - set(matched or [])])
    if not allowed(dataset, cells):
        return {**HIDDEN, "method": describe(plan)[1], "sources": sources}
    measure, method = describe(plan)
    lines = []
    for band, members, matched, avg in rows:
        n = len(members)
        if paired:
            line = f"{len(matched):,} of {n:,} paired patients ({round(len(matched) * 100 / n, 2)}%)"
        elif plan["measure"] in {"mean", "mean_change"}:
            unit = args["unit"]
            if unit == "%" and plan["measure"] == "mean_change":
                unit = "percentage points"
            line = f"{avg} {unit} across {n:,} patients"
        else:
            line = f"{n:,} patients"
        if plan["group"] == "age":
            line = f"Ages {band}–{band + 9}: " + line
        if plan["group"] == "year":
            line = f"{band}: " + line
        lines.append(line)
    if plan["windows"]:
        method += " · Day ties use the last source row. Equidistant follow-ups use the earlier date."
    if plan["group"] != "none":
        method += " · Only groups with recorded matches are included."
    return {
        "kind": "result",
        "answer": measure + "\n" + "\n".join(lines),
        "method": method,
        "sources": sources,
        "context_id": store(dataset, plan),
    }


def follow(plan, text):
    """Carry over the validated plan, never a previous numerical answer."""
    q = " ".join(text.lower().split()).rstrip("?.!")
    years = re.fullmatch(
        r"(?:what about|how about|now use|instead use|and in|try) (?:in |from |between )?((?:19|20)\d\d)(?: (?:through|to|and) ((?:19|20)\d\d))?",
        q,
    )
    if years:
        if ("between " in q or "from " in q) and not years[2]:
            return UNSUPPORTED
        start, end = int(years[1]), int(years[2] or years[1])
        if start > end:
            return UNSUPPORTED
        plan.update(start=start, end=end)
    elif re.fullmatch(
        r"(?:now |can you )?(?:split|break|group|show) (?:that |it |them |the results )?(?:down )?by (?:age band|age group|year|calendar year)s?",
        q,
    ):
        plan["group"] = "age" if "age" in q else "year"
    elif re.fullmatch(
        r"(?:what about|how about|only|now use) (?:patients )?(?:aged |age |at least )?(\d{1,3})(?: or older| and older| and above)",
        q,
    ):
        floor = int(re.search(r"\d+", q)[0])
        if floor > 125:
            return UNSUPPORTED
        plan.update(minimum=floor, maximum=None)
    else:
        return None
    # Rebuild the masked grouping directive after a contextual change.
    plan["stem"] = re.sub(
        r"\bby (?:calendar )?year\b|\bby age (?:bands?|groups?)\b|\b(?:yearly|annually|annual)\b",
        "",
        plan["stem"],
    ).strip()
    if plan["group"] != "none":
        plan["stem"] += " by age bands" if plan["group"] == "age" else " by year"
    return plan
