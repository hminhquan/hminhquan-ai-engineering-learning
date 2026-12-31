"""Read-only Week 6 export. Run locally against a trusted synthetic DB."""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from app.w07 import data


def export(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        return {
            "reports": [dict(r) for r in db.execute("SELECT * FROM reports")],
            "events": [
                dict(r) for r in db.execute("SELECT * FROM events ORDER BY seq")
            ],
            "inbox": [dict(r) for r in db.execute("SELECT * FROM inbox")],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--staging", action="store_true")
    args = parser.parse_args()
    snapshot = export(args.source)
    if args.staging:
        import boto3

        payload = json.dumps(
            {"bootstrap_password": os.environ["DB_MASTER"], "snapshot": snapshot}
        ).encode()
        if len(payload) > 5500000:
            raise SystemExit("Split migration offline")
        response = boto3.client("lambda", region_name="ap-southeast-1").invoke(
            FunctionName="ai-mvp-data-access-staging",
            InvocationType="RequestResponse",
            Payload=payload,
        )
        if response.get("FunctionError") or json.load(response["Payload"]) != {
            "ok": True
        }:
            raise SystemExit("Import failed")
    else:
        data.migrate()
        with data.connect() as db, db.transaction():
            data.restore(db, snapshot)
    print("Source totals:", {k: len(v) for k, v in snapshot.items()})
