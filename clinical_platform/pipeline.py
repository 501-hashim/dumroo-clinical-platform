import csv
from itertools import islice
import hmac
import json
import os
import sqlite3
import tempfile
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

from .clean import CODE, DRUGS, REQUIRED, UNITS, Reject, clean
from .privacy import secret

PII = set("Id PATIENT ENCOUNTER PAYER SSN DRIVERS PASSPORT PREFIX FIRST LAST SUFFIX MAIDEN BIRTHPLACE ADDRESS CITY STATE COUNTY ZIP LAT LON".split())
KNOWN = set.union(PII, *map(set, REQUIRED.values()), set("DESCRIPTION BASE_COST PAYER_COVERAGE DISPENSES TOTALCOST REASONCODE REASONDESCRIPTION MARITAL RACE ETHNICITY GENDER HEALTHCARE_EXPENSES HEALTHCARE_COVERAGE".split()))


def sources(folder, mapping):
    paths = {}
    for table, required in REQUIRED.items():
        path = folder / mapping.get(table, table + ".csv")
        if table not in mapping and not path.exists():
            path = folder / (table + "(2).csv")
        if not path.is_file():
            raise ValueError("Missing input for " + table)
        with path.open(encoding="utf-8-sig", newline="") as f:
            cols = next(csv.reader(f), [])
        if len(set(cols)) != len(cols) or not set(required) <= set(cols):
            raise ValueError("Invalid schema for " + table)
        paths[table] = (path, cols)
    return paths


def frames(path, columns, size):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader) != columns:
            raise ValueError("Schema changed during processing")
        while rows := list(islice(reader,size)):
            if any(len(row) != len(columns) for row in rows):
                raise ValueError("Malformed CSV record width")
            yield pd.DataFrame(rows,columns=columns)


def process(paths, run, dataset, emit, chunk_size=10000):
    key = secret()
    drugs = dict(DRUGS)
    if os.getenv("DRUG_CATALOG"):
        drugs.update(json.loads(Path(os.environ["DRUG_CATALOG"]).read_text()))
    births = {}
    reports = {}
    with tempfile.TemporaryDirectory() as folder:
        seen = sqlite3.connect(Path(folder) / "seen.db")
        try:
            seen.execute("CREATE TABLE seen (digest BLOB PRIMARY KEY) WITHOUT ROWID")
            for table, (path, cols) in paths.items():
                seen.execute("DELETE FROM seen")
                totals, reasons, missing, vocabulary = (Counter() for _ in range(4))
                labels = [c if c in KNOWN else f"extra_column_{i}" for i,c in enumerate(cols)]
                types = {c:set() for c in labels}
                for frame in frames(path, cols, chunk_size):
                    batch = defaultdict(list)
                    for c,label in zip(cols,labels):
                        series = frame[c]
                        missing[label] += int(series.eq("").sum())
                        nonblank = series[series.ne("")]
                        if len(nonblank):
                            if c in {"START","STOP","BIRTHDATE","DEATHDATE","DATE"}:
                                types[label].add("date-like")
                            elif nonblank.str.fullmatch(r"[+-]?\d+(\.\d+)?").all():
                                types[label].add("numeric-like")
                            else:
                                types[label].add("text")
                    for values in frame.itertuples(index=False,name=None):
                        totals["rows"] += 1
                        index = totals["rows"] + 1
                        row = dict(zip(cols, values))
                        code = row.get("CODE","")
                        if CODE.fullmatch(code) or (table == "observations" and code in UNITS):
                            if table == "observations":
                                typ = row["TYPE"] if row["TYPE"] in {"numeric","text","categorical"} else "other"
                                unit = row["UNITS"] if row["UNITS"] in UNITS.get(code,[]) else "other/blank"
                                vocabulary[f"{code}|{typ}|{unit}"] += 1
                            elif table == "medications":
                                entry = drugs.get(code)
                                desc = entry[0] if entry and entry[0].casefold().split()==row["DESCRIPTION"].casefold().split() else "unverified"
                                vocabulary[f"{code}|{desc}"] += 1
                        digest = hmac.digest(key,json.dumps(values,ensure_ascii=False,separators=(",",":")).encode(),"sha256")
                        try:
                            if not seen.execute("INSERT OR IGNORE INTO seen VALUES (?)",(digest,)).rowcount:
                                raise Reject("duplicate")
                            records, flags = clean(table,row,index,dataset,key,births,drugs)
                            for name, rows in records.items():
                                batch[name].extend(rows)
                            totals["accepted"] += 1
                        except Reject as exc:
                            flags = [str(exc)]
                            totals["removed"] += 1
                        for reason in flags:
                            reasons[reason] += 1
                            batch["audit_logs"].append((run,table,index,reason))
                    emit(batch)
                reports[table] = dict(totals=totals, reasons=reasons, missing=missing,
                    column_types={c:sorted(t) for c,t in types.items()}, pii_columns=sorted(set(cols)&PII),
                    vocabulary=vocabulary)
        finally:
            seen.close()
    return reports
