"""Approved staging environment only."""

import json
import os
import time

import boto3

from .demo import run


def main():
    fn = "ai-mvp-data-access-staging"
    result = boto3.client("lambda").invoke(
        FunctionName=fn,
        InvocationType="RequestResponse",
        Payload=json.dumps(
            {"bootstrap_password": os.environ.pop("DB_MASTER")}
        ).encode(),
    )
    if result.get("FunctionError") or json.load(result["Payload"]) != {"ok": True}:
        raise SystemExit("Migration failed")
    config = json.loads(os.environ.pop("RUNTIME_JSON"))
    for k in ("member", "pm"):
        os.environ["W07_" + k.upper()] = config[k]
    rows = run()
    if any(x["status"] != "PASS" for x in rows):
        raise SystemExit("Staging checks failed")
    trace = next(x["trace"] for x in rows if x["name"] == "ready")
    logs = boto3.client("logs")
    for name in (fn, "ai-mvp-application-staging"):
        for _ in range(12):
            if logs.filter_log_events(
                logGroupName="/aws/lambda/" + name,
                filterPattern='"' + trace + '"',
                limit=1,
            )["events"]:
                break
            time.sleep(5)
        else:
            raise SystemExit("Trace missing")


if __name__ == "__main__":
    main()
