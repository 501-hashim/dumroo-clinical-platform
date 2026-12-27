import argparse
import json
import re
import sys
import uuid
from pathlib import Path

from .db import ingest
from .pipeline import REQUIRED, process, sources


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command",choices=["profile","ingest"])
    parser.add_argument("--data-folder",type=Path,required=True)
    parser.add_argument("--file",metavar="TABLE=NAME",action="append",default=[])
    parser.add_argument("--dataset",default="clinical",type=str)
    parser.add_argument("--report",type=Path)
    args = parser.parse_args()
    try:
        mapping = dict(item.split("=",1) for item in args.file)
        if set(mapping)-set(REQUIRED) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}",args.dataset):
            raise ValueError()
        paths = sources(args.data_folder,mapping)
        if args.report and args.report.resolve() in {p.resolve() for p,_ in paths.values()}:
            raise ValueError("Output overlaps a source file")
        if args.command == "profile":
            run = uuid.uuid4()
            result = {"run":str(run),"tables":process(paths,run,None,lambda batch: None)}
        else:
            dataset,run,reports = ingest(args.data_folder,mapping,args.dataset)
            result = {"dataset":str(dataset),"run":str(run),"tables":reports}
        output = json.dumps(result,indent=2)
        if args.report:
            args.report.write_text(output,encoding="utf8")
            print("Completed run",run)
        else:
            print(output)
    except Exception:
        sys.exit("Command failed. Check configuration, input schema, database availability and run status.")


if __name__ == "__main__":
    main()
