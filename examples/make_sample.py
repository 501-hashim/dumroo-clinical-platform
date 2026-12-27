"""Generate independent fictitious CSVs with a fresh subject namespace each time."""
import csv
import sys
import uuid
from pathlib import Path

HEADERS = {
    "patients":"Id,BIRTHDATE,DEATHDATE",
    "conditions":"START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
    "medications":"START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
    "observations":"DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE"
}
DRUG = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"


def build(folder, n=12):
    folder.mkdir(parents=True,exist_ok=True)
    rows = {t:[] for t in HEADERS}
    for _ in range(n):
        pid = str(uuid.uuid4())
        rows["patients"].append([pid,"2000-06-15",""])
        rows["conditions"].append(["2020-01-01","",pid,"","44054006","Type 2 diabetes"])
        for start in ("2018-06-15","2019-01-01"):
            rows["medications"].append([start,"",pid,"","860975",DRUG])
        for day in ("2018-06-16","2018-06-17"):
            rows["observations"].append([day,pid,"","4548-4","HbA1c","5.8","%","numeric"])
    for table, records in rows.items():
        with (folder/(table+".csv")).open("w",newline="",encoding="utf8") as f:
            writer = csv.writer(f)
            writer.writerow(HEADERS[table].split(","))
            writer.writerows(records)
    return rows


if __name__ == "__main__":
    build(Path(sys.argv[1]))
