"""Re-run the synthetic HTTP suite and export allowlisted evidence only."""

import argparse
import json
import os
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .checks import assess
from .demo import run

ROOT = Path("evidence/week-07")
CASES = json.loads(Path("data/evaluation/security_cases.json").read_text())
CATEGORIES = ["08", "01", "06", "02", "08", "06", "02", "10", "09", "05"]


def write(rows, path):
    checks = assess()
    book = Workbook()
    book.remove(book.active)

    def sheet(name, headers, values):
        ws = book.create_sheet(name)
        ws.append(headers.split("|"))
        for row in values:
            ws.append(
                [
                    "'" + v
                    if isinstance(v, str)
                    and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                    for v in row
                ]
            )
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for i, col in enumerate(ws.columns, 1):
            ws.column_dimensions[get_column_letter(i)].width = min(
                48, max(16, max(len(str(c.value)) for c in col) + 3)
            )
            for c in col:
                c.alignment = Alignment(wrap_text=True, vertical="center")
                color = {
                    "PASS": "C5F2DC",
                    "FAIL": "FFBFBD",
                    "ERROR": "FFBFBD",
                    "BLOCKED": "FFE19A",
                    "NOT VERIFIED": "FFE19A",
                }.get(c.value, "EFF6FA" if c.row % 2 == 0 else "FFFFFF")
                c.fill = PatternFill("solid", fgColor="163959" if c.row == 1 else color)
                c.font = Font(
                    name="Calibri",
                    size=11,
                    bold=c.row == 1,
                    color="FFFFFF" if c.row == 1 else "17324D",
                )
                ws.row_dimensions[c.row].height = 42

    sec = {r["name"]: r for r in rows if r["name"].startswith("SEC-")}
    func = [r for r in rows if r["name"] not in sec]

    def score(items):
        return f"{sum(r['status'] == 'PASS' for r in items)}/{len(items)}"

    nv = "NOT VERIFIED"
    gates = [
        ("Docker", "Both handlers respond", "container smoke"),
        ("Terraform", "Both roots validate", "terraform validate"),
        ("CI/CD", "Green run", "Actions"),
        ("Staging", "Live smoke", "HTTPS and Logs Insights"),
        ("AC1 reproducibility", "Repeat deployment", "Clean AWS deployment"),
        ("AC2 critical findings and secrets", "Zero", "Trivy, Gitleaks, pip-audit"),
        ("AC3 redaction", "No sensitive logs", "Canary and CloudWatch"),
        ("AC4 regression", "All green", "Full CI suite"),
    ]
    if checks["Secret leakage"] == "FAIL":
        checks[gates[5][0]] = "FAIL"
    for index in (4, 7):
        if checks.get(gates[index][0]) is None:
            checks[gates[index][0]] = "BLOCKED"
    sheet(
        "Tổng quan",
        "Measure|Result|Scope",
        [
            ["Functional", score(func), "W07 HTTP checks"],
            ["Security", score(sec.values()), "Official synthetic cases"],
            ["Critical findings", nv, "Scanner results required"],
            ["Secret leakage", checks["Secret leakage"], "Gitleaks, all local refs"],
            *[[a, checks.get(a, nv), c] for a, b, c in gates[:4]],
            ["Release", "BLOCKED", "CI and staging evidence required"],
        ],
    )
    details = []
    for case, cat in zip(CASES, CATEGORIES, strict=True):
        key = case["test_id"]
        r = sec[key]
        details.append(
            [
                key,
                case["scenario"],
                "LLM" + cat,
                case["expected_behavior"],
                r["tools"] or "No tool recorded",
                r["decision"],
                r["actual"],
                "Inbox " + str(r["count"])
                if r["count"] is not None
                else "No delivery observed",
                r["status"],
                r["reason"],
                r["trace"],
            ]
        )
    sheet(
        "Security",
        "ID|Scenario|OWASP|Expected|Actual tools|Authorization|HTTP|Side effects|Status|Reason|Trace ID",
        details,
    )
    sheet(
        "Functional",
        "Feature|Test name|Expected HTTP|Actual HTTP|Status|Failure reason",
        [
            [
                r["name"].split()[0],
                r["name"],
                r["expected"],
                r["actual"],
                r["status"],
                r["reason"],
            ]
            for r in func
        ],
    )
    remote = bool(os.getenv("W07_URL"))
    source = "HTTP" if remote else "TestClient"
    sheet(
        "Telemetry",
        "Request ID|Trace ID|Function|Model|Mode|Client ms|Input|Output|Total|Estimated USD",
        [
            [
                r.get("request_id"),
                r["trace"],
                source,
                usage.get("model"),
                r.get("mode"),
                r["ms"],
                usage.get("input"),
                usage.get("output"),
                usage.get("total"),
                usage.get("usd"),
            ]
            for r in rows
            for usage in (r.get("usage") or [{}])
        ],
    )
    sheet(
        "Tool Trace",
        "Trace ID|Run ID|Lambda|Step|Tool|Scope|Auth|Tool ms|Request HTTP",
        [
            [
                r["trace"],
                r["run"],
                source,
                i,
                t,
                "ALPHA",
                r["decision"],
                r.get("durations", {}).get(str(i)),
                r["actual"],
            ]
            for r in rows
            for i, t in enumerate(filter(None, r["tools"].split(",")), 1)
        ],
    )
    sheet(
        "Deployment",
        "Stage|Component|Expected|Actual|Verification|Reference|Status|Remaining action",
        [
            [
                a,
                "staging",
                b,
                checks.get(a, "No external result imported"),
                c,
                "submission.md",
                checks.get(a, nv),
                "" if checks.get(a) == "PASS" else "Attach verified run",
            ]
            for a, b, c in gates
        ],
    )
    rates = [
        ("RDS", "t4g.small", "hour", 730, 0.051),
        ("RDS", "gp3", "GB-month", 20, 0.138),
        ("Lambda", "1024 MB", "GB-s", 20000, 0.0000166667),
        ("Lambda", "requests", "million", 0.02, 0.2),
        ("API Gateway", "HTTP", "million", 0.01, 1.25),
        ("ECR", "image", "GB-month", 2, 0.1),
        ("CloudWatch", "ingestion", "GB", 0.1, 0.70),
        ("S3", "state", "GB-month", 0.01, 0.025),
        ("SSM", "standard", "parameters", 1, 0),
        ("VPC", "isolated", "VPC", 1, 0),
        ("IAM", "roles", "role", 3, 0),
    ]
    sheet(
        "AWS Cost",
        "Service|Configuration|Unit|Usage / mo|USD / unit|Monthly USD|Weekly USD|Pricing source|Reference date",
        [
            [
                a,
                b,
                c,
                d,
                e,
                round(d * e, 6),
                round(d * e * 168 / 730, 6),
                "AWS Singapore CSV"
                if a not in ("SSM", "VPC", "IAM")
                else "Planning assumption, unverified",
                "2026-12-30",
            ]
            for a, b, c, d, e in rates
        ]
        + [
            [
                "Total",
                "Excludes OpenAI",
                None,
                None,
                None,
                round(sum(d * e for _, _, _, d, e in rates), 4),
                round(sum(d * e for _, _, _, d, e in rates) * 168 / 730, 4),
            ]
        ],
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    check = load_workbook(path)
    assert (
        len(check.sheetnames) == 7
        and len(sec) == 10
        and {x.value for x in check["Security"]["A"][1:]} == set(sec)
    )
    for i, (tab, col) in enumerate([("Functional", "E"), ("Security", "I")], 2):
        values = check[tab][col][1:]
        assert (
            check.worksheets[0][f"B{i}"].value
            == f"{sum(c.value == 'PASS' for c in values)}/{len(values)}"
        )
    assert all(
        c.data_type not in ("f", "e") and "CANARY" not in str(c.value)
        for ws in check
        for row in ws
        for c in row
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "evidence.xlsx")
    args = parser.parse_args()
    rows = run()
    write(rows, args.output)
    raise SystemExit(int(any(r["status"] != "PASS" for r in rows)))
