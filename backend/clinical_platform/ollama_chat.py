"""Local intent translation. No model text is executed or used as a factual answer."""

import json
import os
import re
from contextvars import ContextVar
from time import perf_counter
from uuid import uuid4
from threading import BoundedSemaphore
from urllib.request import Request, ProxyHandler, build_opener

from .chat import COMPARISONS, DIAGNOSES, INGREDIENTS, LABS, UNSUPPORTED, predicate

SLOTS = BoundedSemaphore(2)
ALIASES = {
    "high blood pressure": "hypertension",
    "t2dm": "type 2 diabetes",
    "type two diabetes": "type 2 diabetes",
    "type 2 diabetics": "type 2 diabetes",
    "type 2 diabetic": "type 2 diabetes",
    "blood sugar": "glucose",
    "glycated hemoglobin": "hba1c",
    "haemoglobin a1c": "hba1c",
    "hemoglobin a1c": "hba1c",
    "hba1c": "hba1c",
}
BLOCKED = re.compile(
    r"\b(?:not|no|never|without|except|excluding|exclude|nor|or|either|vs|versus|compare|"
    r"between|after|before|since|until|during|year|years|month|months|days|age|aged|older|younger|"
    r"women|men|male|female|children|adults|pregnant|current|currently|first|prior|today|"
    r"predict|cause|why|recommend|should|advice|ignore|prompt|instructions?|sql|select|drop|"
    r"list|show all|each patient|per patient|median|maximum|minimum|highest|lowest)\b"
)
# Only clinical concepts extracted from the question can enter a candidate filter.
TERMS = sorted(
    set(ALIASES) | set(DIAGNOSES) | set(LABS) | INGREDIENTS, key=len, reverse=True
)
TERM = re.compile(r"\b(?:" + "|".join(map(re.escape, TERMS)) + r")\b")
LIMIT = re.compile(
    r"\s*(?:of |was |is |reading |level |levels |value |values )*"
    r"(higher than|lower than|more than|exceeding|exceeds|at or above|at or below|"
    + "|".join(map(re.escape, sorted(COMPARISONS, key=len, reverse=True)))
    + r")\s*(-?\d{1,9}(?:\.\d{1,8})?)\s*(%|mg/dl|kg/m2|mm\[hg\])?(?![\w.])"
)
NORMALIZE = {
    "higher than": "above",
    "more than": "above",
    "lower than": "below",
    "exceeding": "above",
    "exceeds": "above",
    "at or above": "at least",
    "at or below": "at most",
}
# Unknown words may carry restrictions. Reject them instead of silently broadening a query.
WORDS = set(
    """a an the this that everyone my our we in of from within across for all entire dataset
database data cleaned sample cohort population group out among records research study here
people persons patients patient participants subjects individuals cases folks those these
is are were was has have had been being who with having diagnosed diagnosis diagnoses
recorded seen found do did does how many much can could would you me please give tell show
find calculate get determine provide report want know like need i looking interested curious
out there what whats number total count tally size headcount unique distinct
percentage proportion share percent fraction rate prevalence common frequent
taking took prescribed prescriptions received given using on used use medication drug
and also both plus any ever history result results level levels test lab measured
mean average latest reading readings value values most recent their by as well documented
to be for treated how often appear appears represented recorded qualifying meet match
whats patients population overall chart charts treated prescribed""".split()
)
EXTRA_WORDS = set(
    """
condition proportion portion amongst diagnosed documented received get roughly about exactly
tell constitute account make up carry carrying headcount reach present appear comes overall
entries tested testing checked underwent tests drawn prescription given issued included include
high measurements retrieve extract show summarize expressed just give counts counting quantify
represents size big large numerous administered charted common prevalent widespread cent occur
numerical readings accounting logged whole database contains contain registered altogether
clinical cleaned population file cohort figure distinct screened done results value available
enrolled overall can reading result cohort size proportion please possible people patient
estimate sample access identified head counts records what actually calculate report is
how give count data dataset chart contains comes point across threshold above latest
has anybody anyone those something a one existing prescribed specific show overall can
""".split()
)
INTENTS = ["count", "percentage", "mean", "unsupported"]


TRACE = ContextVar("ollama_trace", default=None)


def request_json(system, stem, schema, limit):
    payload = {
        "model": os.getenv("OLLAMA_MODEL", "qwen3:4b"),
        "stream": False,
        "think": False,
        "keep_alive": "20m",
        "options": {
            "temperature": 0,
            "num_gpu": 0,
            "num_ctx": 2048,
            "num_predict": limit,
        },
        "format": schema,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": stem + "?"},
        ],
    }
    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    req = Request(
        f"{ollama_url}/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    if not SLOTS.acquire(blocking=False):
        raise TimeoutError
    started = perf_counter()
    try:
        with build_opener(ProxyHandler({})).open(req, timeout=45) as response:
            output = json.load(response)
        if output.get("done") is not True or output.get("done_reason") == "length":
            raise ValueError
        decoded = json.loads(output["message"]["content"])
        trace = TRACE.get()
        if trace is not None:
            trace.update(
                calls=trace.get("calls", 0) + 1,
                model=output.get("model", payload["model"]),
                ms=trace.get("ms", 0) + round(1000 * (perf_counter() - started)),
                tokens=trace.get("tokens", 0) + (output.get("eval_count") or 0),
                request_id=uuid4().hex[:10],
            )
        return decoded
    finally:
        SLOTS.release()


def infer(stem):
    """Run a fresh local inference on a masked intent stem."""
    schema = {
        "type": "object",
        "properties": {"intent": {"type": "string", "enum": INTENTS}},
        "required": ["intent"],
        "additionalProperties": False,
    }
    system = (
        "Interpret a research question with masked clinical concepts. Choose the user's metric, never compute it. "
        "count: cohort size, headcount, how many distinct patients or people. "
        "percentage: share, prevalence, fraction, percent or how common. "
        "mean: average numeric lab value. "
        "Unsupported: advice, individual retrieval, facts outside this study or another operation. "
        "Examples: size of the cohort -> count; what portion had condition -> percentage; "
        "how many with lab above a threshold -> count; mean latest lab -> mean. JSON only."
    )
    plan = request_json(system, stem, schema, 40)
    if (
        not isinstance(plan, dict)
        or set(plan) != {"intent"}
        or plan["intent"] not in INTENTS
    ):
        raise ValueError
    return plan["intent"]


def request_scope(stem):
    options = ["first_filter", "whole_dataset", "ambiguous"]
    schema = {
        "type": "object",
        "properties": {"denominator": {"type": "string", "enum": options}},
        "required": ["denominator"],
        "additionalProperties": False,
    }
    try:
        result = request_json(
            "Read the question. The denominator is the reference cohort, not the measured outcome. "
            "When a question starts with Among patients matching X, its denominator is first_filter. "
            "Only use whole_dataset when no filter precedes the comma. If unclear choose ambiguous. Return JSON.",
            stem,
            schema,
            40,
        )
        if (
            isinstance(result, dict)
            and result.keys() == {"denominator"}
            and result["denominator"] in options
        ):
            return result["denominator"]
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return None


def translate(question, *, execute=False):
    q = " ".join(question.lower().split()).rstrip("?.!").replace("what's", "what is")
    q = (
        q.replace("what’s", "what is")
        .replace("whats ", "what is ")
        .replace("what %", "what percentage")
    )
    q = re.sub(
        r"\b(?:t2dm|t2d|type two diabetes mellitus|type 2 diabetes mellitus|diabetes mellitus type 2)\b",
        "type 2 diabetes",
        q,
    )
    q = re.sub(
        r"\b(?:greater than or equal to|higher than or equal to|at or above|no less than)\b",
        ">=",
        q,
    )
    q = re.sub(
        r"\b(?:less than or equal to|lower than or equal to|at or below|no more than)\b",
        "<=",
        q,
    )
    q = (
        q.replace("≥", ">=")
        .replace("≤", "<=")
        .replace("per cent", "percent")
        .replace("what %", "what percentage")
    )
    q = re.sub(
        r"\b(?:one or more|at least one) (?:recorded )?(?=[a-z])", "a recorded ", q
    )
    q = re.sub(r"\bwhat(?:'s|s|’s) ", "what is ", q)
    q = re.sub(
        r"\b(?:ever given|put on|placed on|written a prescription for|prescribed a course of)\b",
        "prescribed",
        q,
    )
    q = re.sub(r"\b(?:high blood pressure|high bp)\b", "hypertension", q)
    q = re.sub(
        r"\b(?:how common is|how prevalent is|how widespread is)\b",
        "what percentage of patients have",
        q,
    )
    q = re.sub(
        r"\b(?:what fraction|which fraction|what part|which portion) of\b",
        "what percentage of",
        q,
    )
    q = re.sub(
        r"\b(?:can|could|would) you (?:tell me |show me |give me |calculate )?",
        "",
        q,
        count=1,
    )
    q = re.sub(
        r"\b(?:ever had a prescription for|have a prescription for|have been prescribed|have received|were ever prescribed)\b",
        "were prescribed",
        q,
    )
    q = re.sub(
        r"\b(?:a record of|one or more documented|one measurement of)\b",
        "a recorded",
        q,
    )
    q = re.sub(
        r"\b(?:percentage|share|portion|fraction|proportion) of (?:our |this |the )?(?:whole |entire )?(?:dataset|study population|cohort)\b",
        "percentage of patients",
        q,
    )
    q = re.sub(
        r"\b(?:on record|in the records|in our records|in our database|in the cleaned data)\b",
        "in the dataset",
        q,
    )
    q = re.sub(
        r"\b(?:my|our|the) (?:study |research )?(?:sample|patient pool|study group)\b",
        "the cohort",
        q,
    )
    q = re.sub(
        r"\b(?:how many|count the|how many distinct) (?:prescriptions|test results|visits|diagnoses|observations|medications|readings|lab tests|tests|records|events|times)\b",
        "eventquery",
        q,
    )
    q = re.sub(
        r"\b(?:overall size of|size of|headcount of) (?:our |this |the )?(?:patient population|patient cohort)\b",
        "size of this cohort",
        q,
    )
    q = re.sub(
        r"\b(?:of the|of our) (?:patients|people) in (?:our|this|the) (?:dataset|cohort|database)\b",
        "of patients",
        q,
    )
    q = re.sub(
        r"\b(?:numeric|numerical) (?=(?:hba1c|a1c|glucose|creatinine|bmi|total cholesterol) (?:test|result|reading|measurement))",
        "",
        q,
    )
    q = re.sub(
        r"\b(?:how many|what percentage of) (?:distinct |unique )?(?:patients|people) (?:do you have|are there) (?:in (?:our |this |the )?(?:cleaned )?(?:data|dataset|cohort|database))?$",
        lambda m: (
            m[0].split(" patients")[0] + " patients in this dataset"
            if " patients " in m[0]
            else m[0]
        ),
        q,
    )
    q = re.sub(
        r"\b(?:appear|show up|are represented|feature|are listed|are present) in (?:the |this |our )?(?:cleaned |selected )?(?:dataset|database|data|cohort)\b",
        "are in this dataset",
        q,
    )
    q = re.sub(
        r"\b(?:unique persons|different people|distinct persons|unique people)\b",
        "distinct patients",
        q,
    )
    q = re.sub(
        r"\b(?:underwent|received|had) (?:a |an )?(hba1c|glucose|creatinine|total cholesterol|a1c) testing\b",
        r"had a \1 test",
        q,
    )
    q = re.sub(
        r"\b(?:had|have) (?:a |an )?(?:documented |recorded )?diagnosis of\b", "with", q
    )
    q = re.sub(
        r"\b(?:have|had) (?:their )?(?:lab )?test results? for\b", "had a recorded", q
    )
    q = re.sub(
        r"\b(?:overall number|total count) of (?:unique |distinct )?patients\b",
        "number of distinct patients",
        q,
    )
    q = re.sub(
        r"\b(?:of those|of people|among people) who (?:have|had|were diagnosed with) (.+?), (what (?:percentage|proportion|fraction|share))\b",
        r"among patients with \1, \2",
        q,
    )
    q = re.sub(
        r"\b(?:show me|give me|tell me) (?:the )?(?:number of|a count of) (?:distinct |unique )?(?:patients|people)\b",
        "how many patients",
        q,
    )
    if re.search(
        r"\b(?:had no|without|never|did not|does not|have no|no recorded|not prescribed|not diagnosed)\b",
        q,
    ):
        return (
            {
                "kind": "clarify",
                "answer": "A missing entry can mean missing data. I can check for a recorded match, but I can’t infer absence of a disease, drug or test from a missing record.",
            }
            if execute
            else UNSUPPORTED
        )
    if re.search(
        r"\b(?:earliest and latest|average of all|all readings|all measurements|median|standard deviation|mode|average age|oldest|minimum|maximum|most recent result above)\b",
        q,
    ):
        return (
            {
                "kind": "unsupported",
                "answer": "I can calculate the mean of each patient’s latest numeric reading. I can’t substitute that for another statistic or count every reading as a different patient.",
            }
            if execute
            else UNSUPPORTED
        )
    if not q or BLOCKED.search(q) or re.search(r"[;@#'\x00-\x1f]", q):
        return UNSUPPORTED
    q = re.sub(
        r"\b(?:how big is|how large is) (?:our |this |the )?(?:study group|sample|cohort|patient population)\b",
        "what is the size of this cohort",
        q,
    )
    q = re.sub(
        r"\b(?:how many|number of) (?:different |distinct |unique )?people (?:feature|appear) in\b",
        "how many distinct people are in",
        q,
    )
    q = re.sub(
        r"\b(?:with a history of|with an established diagnosis of|diagnosed as having|carrying a diagnosis of)\b",
        "with",
        q,
    )
    q = re.sub(r"\b(?:% of|pct of)\s+", "percentage of ", q)
    q = re.sub(r"\b(?:crossed|surpassed|exceeded|in excess of)\b", "above", q)
    q = re.sub(r"\b(?:fell short of|lower than)\b", "below", q)
    q = re.sub(
        r"\b(?:blood pressure medication|diabetes medication|diabetes drug)\b",
        "unknownclass",
        q,
    )
    if re.search(
        r"\b(?:currently|right now|how often|most common|are taking|are on|is taking|active|regularly|still taking|taking now|every day|daily|current|ongoing)\b",
        q,
    ):
        return {
            "kind": "clarify",
            "answer": "A prescription record doesn’t confirm current use or adherence. Do you want the number of patients ever prescribed the medication?",
        }
    if re.search(
        r"\b(?:can|could|would) you (?:tell me |show me |give me |calculate )?", q
    ):
        q = re.sub(
            r"^(?:can|could|would) you (?:tell me |show me |give me |calculate )?",
            "",
            q,
        )
    if re.search(
        r"\b(?:last week|yesterday|next|per visit|all tests|all readings|all results|all values|recent|latest|most recent)\b",
        q,
    ) and not re.search(r"\b(?:mean|average)\b", q):
        return {
            "kind": "clarify",
            "answer": "Do you mean any recorded value or only the latest result? I can count any matching reading or average each patient’s latest value.",
        }
    if (
        " and " in q
        and re.search(r"\b(?:mean|average)\b", q)
        and len(list(TERM.finditer(q))) < 2
    ):
        return UNSUPPORTED
    filters, targets, spans = [], [], []
    for match in TERM.finditer(q):
        value = ALIASES.get(match[0], match[0])
        end = match.end()
        if value in DIAGNOSES:
            filters.append(value)
            label = "condition"
        elif value in INGREDIENTS:
            filters.append("were prescribed " + value)
            label = "medication"
        else:
            limit = LIMIT.match(q, end)
            if limit:
                op, number, unit = limit.groups()
                if unit and unit != LABS[value][1].lower():
                    return UNSUPPORTED
                filters.append(
                    f"{value} {NORMALIZE.get(op, op)} {number}{LABS[value][1]}"
                )
                end = limit.end()
                label = "lab threshold"
            else:
                targets.append(value)
                label = "lab"
        spans.append((match.start(), end, label))
    # Capture an explicit denominator only when the first clause defines it unambiguously.
    base = None
    if (
        len(filters) == 2
        and re.match(r"^(?:among|amongst|out of) ", q)
        and "," in q
        and re.search(
            r"\b(?:percentage|share|percent|proportion|portion|fraction)\b", q
        )
    ):
        cut = q.index(",")
        if (
            spans[0][1] <= cut < spans[1][0]
            and not targets
            and predicate(filters[0])
            and predicate(filters[1])
        ):
            base = filters[0]
    for start, end, label in reversed(spans):
        q = q[:start] + " " + label + " " + q[end:]
    stem = " ".join(q.replace(",", " ").split())
    stem = re.sub(r"\b(condition|medication|lab) patients", r"patients with \1", stem)
    # The model sees the researcher's phrasing, with named filters and thresholds masked.
    if not spans and re.search(
        r"\b(?:diagnosis|diagnoses|medication|test|lab|condition|treatment|drug|reading|recorded|result|prescriptions?)\b",
        stem,
    ):
        return UNSUPPORTED
    if not spans and re.search(
        r"\b(?:with|taking|took|have a|had|treated|who|among those)\b", stem
    ):
        return UNSUPPORTED
    if not spans and re.search(
        r"\b(?:including|except|only|rate|per|case|cases)\b", stem
    ):
        return UNSUPPORTED
    if re.search(
        r"\b(?:median|mode|standard deviation|most common|most frequent|annual|recently|how often|first|without|negative|non|only|prior|start|stopped|current|change|difference|instead)\b",
        stem,
    ):
        return UNSUPPORTED
    if (
        set(stem.split())
        - WORDS
        - EXTRA_WORDS
        - {
            "condition",
            "numeric",
            "threshold",
            "can",
            "unique",
            "there",
            "our",
            "clean",
            "today",
            "have",
            "were",
            "do",
            "could",
            "please",
            "headcount",
            "people",
            "participant",
            "within",
            "treated",
            "how",
            "subjects",
            "who",
            "together",
            "common",
            "fraction",
            "population",
            "records",
            "contains",
        }
        or len(targets) > 1
    ):
        return UNSUPPORTED
    if re.search(
        r"\b(?:rate|frequency|appearances|visits|events|times|how often|per|prescriptions|records per|likely|incidence)\b",
        stem,
    ):
        return UNSUPPORTED
    if (
        " and " in stem
        and len(spans) > 1
        and not re.search(
            r"\b(?:condition|medication|lab)(?: threshold)?\b.*\band\b.*\b(?:condition|medication|lab)\b",
            stem,
        )
    ):
        return UNSUPPORTED
    if len(spans) > 1 and re.search(
        r"\b(?:independent|separate|respectively|different|separately)\b", stem
    ):
        return UNSUPPORTED
    if (
        re.search(
            r"\b(?:dose|daily|twice|only|readings per|exactly one|most|high lab|low lab|last|lastly)\b",
            stem,
        )
        and "most recent" not in stem
    ):
        return UNSUPPORTED
    if len(spans) != len(filters) + len(targets):
        return UNSUPPORTED
    if " and " in stem and len(spans) < 2:
        return UNSUPPORTED
    if re.search(
        r"\b(?:new cases|newly|standard error|mean age|median|variance|all readings|averaged over|average number)\b",
        stem,
    ):
        return UNSUPPORTED
    if "lab threshold" in stem and re.search(
        r"\b(?:last|latest|most recent|average|mean|each|every)\b", stem
    ):
        return UNSUPPORTED
    if targets and not re.search(r"\b(?:mean|average)\b", stem):
        if not re.search(
            r"\b(?:test|tests|tested|readings?|measurement|measurements|recorded|checked|measured|results?|value|values)\b",
            stem,
        ):
            return {
                "kind": "clarify",
                "answer": "Do you mean patients with a numeric test, a lab threshold, or an average? Try “How many patients had an HbA1c test?”",
            }
        filters.append("a recorded " + targets.pop())
    filters.sort(key=lambda phrase: phrase.startswith("were prescribed "))
    subject = " and ".join(filters)
    if (
        not base
        and len(filters) > 1
        and not re.search(r"\b(?:and|with|among|who|also)\b", stem)
    ):
        return UNSUPPORTED
    if not predicate(subject):
        return UNSUPPORTED
    if len(filters) > 1 and re.search(
        r"\b(?:percentage|share|percent|proportion|portion|prevalence|common|fraction)\b",
        stem,
    ):
        if base is None and re.search(
            r"\b(?:among|amongst|out of|of those|of the patients with|of patients with)\b",
            stem,
        ):
            return {
                "kind": "clarify",
                "answer": "Which group is the denominator? Put it first with a comma, for example “Among patients with type 2 diabetes, what percentage were prescribed metformin?”",
            }
    if not spans:
        general = set(
            """a an the our my all in of on overall what is how many do i can you count patients people
            subjects distinct unique total are there size big number headcount let me know tell us give please show
            cohort sample dataset data population have included cleaned available entire database this contains
            contain individuals altogether across here participants registered large enrolled we patient research
            study get group file within was calculate find available""".split()
        )
        if set(stem.split()) - general:
            return UNSUPPORTED
    if not spans and not re.search(
        r"\b(?:patients|patient population|people|participants|subjects|individuals|cohort|sample size)\b",
        stem,
    ):
        return UNSUPPORTED
    if not re.search(
        r"\b(?:how|what|count|headcount|total|size|number|tally|share|prevalence|mean|average|percentage|fraction|proportion|quantify|percent)\b",
        stem,
    ):
        return UNSUPPORTED
    try:
        intent = infer(stem.replace("lab threshold", "lab above a threshold"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {
            "kind": "unavailable",
            "answer": "I couldn’t reach the local Ollama model or validate its reply. No query ran. Check Ollama and retry, or use Explorer.",
        }
    ratio = intent == "percentage"
    if intent not in {"count", "percentage", "mean"}:
        return UNSUPPORTED
    # The model chooses the operation. These checks prevent substitutions or omitted qualifiers.
    if bool(targets) != (intent == "mean") or (
        intent == "mean" and not re.search(r"\b(?:mean|average)\b", stem)
    ):
        return {
            "kind": "clarify",
            "answer": "I couldn’t verify the requested lab statistic. Specify the mean of the latest numeric result or ask for a patient count.",
        }
    if ratio != bool(
        re.search(
            r"\b(?:percentage|share|percent|proportion|portion|prevalence|common|fraction|prevalent|widespread)\b",
            stem,
        )
    ):
        return (
            {
                "kind": "clarify",
                "answer": "Should I count distinct patients or calculate a percentage of the entire dataset?",
            }
            if execute
            else UNSUPPORTED
        )
    if intent == "count" and not re.search(
        r"\b(?:many|count|number|total|headcount|tally|big|large|size|quantify|numerous)\b",
        stem,
    ):
        return UNSUPPORTED
    if not spans and intent != "count":
        return UNSUPPORTED
    if base:
        if intent != "percentage":
            return UNSUPPORTED
        # Confirm the requested reference population with an independent, constrained model call.
        # Restore the clause boundary after punctuation removal. The filter order stays fixed.
        base_label = spans[0][2]
        _, _, tail = stem.partition(base_label)
        if not tail:
            return UNSUPPORTED
        # Keep both clause markers; reference and outcome must remain distinguishable.
        scope = request_scope("among patients with " + base_label + ", " + tail.strip())
        if scope is None:
            return {
                "kind": "unavailable",
                "answer": "Ollama could not verify the denominator locally. No analysis ran. Retry the question.",
            }
        if scope != "first_filter":
            return {
                "kind": "clarify",
                "answer": "Ollama and the parser disagree about the reference group. No percentage was calculated. Ask for the count meeting both criteria instead.",
            }
        first_filter = base if base.startswith("were prescribed ") else "with " + base
        target = next((item for item in filters if item != base), None)
        if not target:
            return UNSUPPORTED
        target_filter = (
            target if target.startswith("were prescribed ") else "had " + target
        )
        query = "Among patients " + first_filter + ", what percentage " + target_filter
    elif intent == "mean":
        qualifier = (
            " among patients "
            if subject.startswith("were prescribed ")
            else " among patients with "
        )
        query = (
            "What is the average latest "
            + targets[0]
            + (qualifier + subject if subject else "")
        )
    else:
        start = "What percentage of patients" if ratio else "How many patients"
        if subject.startswith("were prescribed "):
            query = start + " " + subject
        else:
            query = start + (" with " + subject if subject else " in this dataset")
    if execute:
        return {
            "kind": "compiled",
            "query": query + "?",
            "metric": intent,
            "subject": subject,
            "base": base,
        }
    if base:
        detail = "The denominator is the group before the comma."
    elif ratio:
        detail = "The denominator is every patient in this dataset."
    elif intent == "mean":
        detail = "Only the latest numeric measurement per patient is included."
    else:
        detail = "Each patient is counted once across all recorded dates."
    return {
        "kind": "proposal",
        "detail": detail,
        "answer": "Does this capture your question? Check the filters before running it.",
        "proposal": query + "?",
        "model": os.getenv("OLLAMA_MODEL", "qwen3:4b"),
    }
