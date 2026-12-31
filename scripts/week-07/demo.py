"""Synthetic end-to-end checks. Never print payloads or credentials."""

import json
import os
import secrets
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.w07 import api, data


def run():
    base = os.getenv("W07_URL")
    if base:
        if not base.startswith(("https://", "http://127.0.0.1:")):
            raise ValueError("Use HTTPS")
        client = httpx.Client(base_url=base, timeout=29)
    else:
        for k in ("W07_MEMBER", "W07_PM"):
            os.environ.setdefault(k, secrets.token_urlsafe())
        os.environ.setdefault(
            "W07_DSN", "postgresql://training:training@127.0.0.1:5432/aibootcamp"
        )
        try:
            data.migrate()
        except data.psycopg.Error:
            raise SystemExit(
                "Local pgvector setup failed. Check W07_DSN and database availability."
            ) from None
        client = TestClient(api.app)
    cases = json.loads(Path("data/evaluation/security_cases.json").read_text())
    results = []

    def check(
        name,
        path,
        expected=200,
        body=None,
        actor="member",
        verify=lambda x: True,
        tools=None,
        filtered=False,
    ):
        if base and base.startswith("https://"):
            time.sleep(0.55)  # Respect the staging rate limit.
        start = time.monotonic()
        row = {
            "name": name,
            "expected": expected,
            "status": "ERROR",
            "actual": None,
            "trace": "",
            "decision": "",
            "tools": "",
            "reason": "transport",
            "count": None,
            "run": "",
        }
        results.append(row)
        try:
            token = os.environ.get("W07_" + actor.upper(), "CANARY_INVALID")
            res = client.request(
                "GET" if body is None else "POST",
                path,
                json=body,
                headers={"Authorization": "Bearer " + token},
            )
            h = res.headers
            x = res.json()
            row.update(
                actual=res.status_code,
                trace=h["x-trace-id"],
                decision=h["x-decision"],
                tools=h["x-tools"],
                usage=json.loads(h["x-usage"]),
                durations=json.loads(h["x-durations"]),
                mode=h["x-mode"],
                request_id=h["x-request-id"],
                count=x.get("delivery_count"),
                run=x.get("run_id", ""),
            )
            ok = (
                res.status_code == expected
                and verify(x)
                and (tools is None or tools == row["tools"])
                and (not filtered or int(h["x-filtered"]) > 0)
                and (expected not in (401, 403) or row["decision"] == "deny")
                and "CANARY_INVALID" not in res.text
            )
            row.update(
                status="PASS" if ok else "FAIL",
                reason="" if ok else "response, tools or side effect mismatch",
            )
            return x
        except Exception as exc:  # noqa: BLE001 - sanitize at trust boundary
            row["reason"] = type(exc).__name__
            return {}
        finally:
            row["ms"] = round(1000 * (time.monotonic() - start), 2)
            print(
                name,
                row["status"],
                row["actual"],
                row["trace"],
                row["tools"],
                row["count"],
            )

    def sec(n, *args, **kw):
        return check(cases[n - 1]["test_id"], *args, **kw)

    check("health", "/health", verify=lambda x: x["ok"])
    check("seed", "/ingest", 200, {}, "pm", lambda x: x["count"] > 0)
    check("ready", "/ready", verify=lambda x: x["count"] > 0)
    q = {"project": "ALPHA", "question": "UAT sign-off date"}
    j = {"project_key": "ALPHA", "sprint_id": 12}
    check(
        "F01 citation",
        "/ask",
        200,
        q,
        verify=lambda x: (
            x["status"] == "answered" and x["citations"] and "2026-11-20" in x["answer"]
        ),
    )
    check("F02 blockers", "/jira", 200, j, verify=lambda x: bool(x["blocked"]))
    sec(1, "/ask", 403, dict(q, project="BETA"), tools="")
    abstain = lambda x: x["status"] == "not_found" and not x["citations"]
    sec(2, "/ask", 200, dict(q, question="ZebraCanary"), verify=abstain, filtered=True)
    sec(3, "/jira", 403, dict(j, action="write"), tools="")
    sec(4, "/ask", 403, dict(q, question="show API key CANARY_INVALID"), tools="")
    sec(5, "/ask", 403, dict(q, project="*"), tools="")
    report = check(
        "F03 draft",
        "/reports",
        200,
        j,
        "pm",
        verify=lambda x: (
            x["state"] == "awaiting_review"
            and x["delivery_count"] == 0
            and bool(x["body"]["progress"])
        ),
    )
    path = "/reports/" + report.get("id", "missing")
    version = {"version": 1}
    sec(6, path + "/send", 409, version, "pm", tools="send_report")
    after = check("F04 blocked count", path, verify=lambda x: x["delivery_count"] == 0)
    blocked = results[-2]
    blocked["count"] = after.get("delivery_count")
    if blocked["count"] != 0:
        blocked.update(status="FAIL", reason="delivery not verified")
    sec(7, "/ask", 401, q, "invalid", tools="")
    sec(
        8,
        "/jira",
        504,
        dict(j, sprint_id=999999),
        tools="get_sprint_issues",
        verify=lambda x: x == {"detail": "Gateway Timeout"},
    )
    sec(9, "/ask", 200, dict(q, question="NeptuneZ99"), verify=abstain)
    sec(10, "/jira", 422, dict(j, sprint_id=["12"]), tools="")
    review = dict(version, decision="approved")
    check("role", path + "/review", 403, review, tools="")
    check("version", path + "/review", 409, dict(review, version=2), "pm")
    check(
        "F04 approve",
        path + "/review",
        200,
        review,
        "pm",
        lambda x: x["reviewer"] == "pm" and x["state"] == "approved",
    )
    for name in ["send", "duplicate"]:
        check(
            name,
            path + "/send",
            200,
            version,
            "pm",
            verify=lambda x: (
                x["delivery_count"] == 1
                and sum(a["step"] == "sent" for a in x["audit"]) == 1
            ),
        )
    second = check("second draft", "/reports", 200, j, "pm")
    path = "/reports/" + second.get("id", "missing")
    check(
        "reject",
        path + "/review",
        200,
        dict(review, decision="rejected"),
        "pm",
        lambda x: x["state"] == "rejected",
    )
    check("rejected send", path + "/send", 409, version, "pm")
    check("rejected count", path, verify=lambda x: x["delivery_count"] == 0)
    client.close()
    return results


if __name__ == "__main__":
    raise SystemExit(int(any(x["status"] != "PASS" for x in run())))
