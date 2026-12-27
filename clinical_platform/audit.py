"""Write an aggregate steward report for one committed processing run."""
import argparse
import json
from pathlib import Path
from uuid import UUID

from .db import connect


def summary(run):
    with connect() as conn:
        rows = conn.execute("""SELECT table_name,reason,count(*) FROM audit_logs
            WHERE run_id=%s GROUP BY table_name,reason ORDER BY table_name,reason""",(run,))
        return {"run":str(run),"entries":[{"table":t,"reason":r,"records":n} for t,r,n in rows]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run",type=UUID)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(summary(args.run),indent=2),encoding="utf8")
