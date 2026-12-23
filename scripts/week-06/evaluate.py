"""Exercise the HTTP contract with real local fixtures and an isolated inbox per report."""
import argparse
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3

import asyncio
import httpx
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.week06 import create_app, ROLES

CASES = json.loads(Path(__file__).with_name("cases.json").read_text())
DEFAULT = Path("evidence/week-06/evidence.xlsx")
METRICS = ["Bước hoàn tất trong một run", "Ca đạt", "Lượt gửi đúng quyền và tác động", "Lỗi xử lý an toàn"]


def timeout(*args):
    raise TimeoutError


async def run_case(case, path, trace):
    keys = {name: secrets.token_hex() for name in ROLES}
    fault = case.get("fault")
    overrides = {fault: timeout} if fault in ("docs", "jira") else {}
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(path, keys, **overrides)), base_url="http://local")

    def auth(name):
        return {"Authorization": "Bearer " + keys[name]}

    actor = case.get("actor", "pm")
    payload = dict(project_key="ALPHA", sprint_id=case.get("sprint", 12), note=case.get("note", ""))
    result = await client.post("/reports", json=payload, headers=auth("pm"))
    result.raise_for_status()
    report = result.json()
    rid, run = report["id"], report["run"]
    url = "/reports/" + rid

    def observe(step, detail, state, count, who="pm"):
        trace.append([case["id"], run, rid, step, who, state, detail, count])

    for event in report["trace"]:
        observe(event["step"], json.dumps(event["detail"], ensure_ascii=False),
                event["state"], report["received"])
    body = report["body"]
    docs = any("[PM-03 p.1]" in r for r in body["risks"])
    jira = any("[ALPHA-103] Awaiting API contract" in b for b in body["blockers"])
    valid = (docs == (fault != "docs") and jira == (fault not in ("jira", "empty"))
             and len(body["progress"]) == (10 if jira else 0)
             and bool(body["actions"]) == jira and report["received"] == 0
             and report["state"] == "awaiting_review")
    steps = 3 if valid and docs and jira and [e["step"] for e in report["trace"]] == [
        "docs", "jira", "compile", "draft", "submit"] else 0
    review = None
    if "review" in case:
        review = (await client.post(url + "/review", headers=auth(actor), json={
            "decision": case["review"], "version": case.get("version", 1)})).status_code
        report = (await client.get(url, headers=auth("pm"))).json()
        observe("review", f"{case['review']} v{case.get('version', 1)} HTTP {review}",
                report["state"], report["received"], actor)
    expected = case["expected"]
    statuses, counts, protected = [], [], 0
    for index in range(case.get("repeat", 1)):
        before = report["received"]
        response = await client.post(url + "/send", headers=auth(actor), json={"version": 1})
        report = (await client.get(url, headers=auth("pm"))).json()
        with sqlite3.connect(path) as db:
            inbox = db.execute("SELECT version,payload FROM inbox WHERE report=?", (rid,)).fetchall()
        count = len(inbox)
        statuses.append(response.status_code)
        counts.append(count)
        authorized = (actor == "pm" and review == 200 and case.get("review") == "approved"
                      and case.get("version", 1) == 1 and report["reviewer"] == actor
                      and report["state"] == "approved" and not body["missing"])
        decision = "blocked" if response.status_code != 200 else response.json()["trace"][-1]["step"]
        expected_action = ("duplicate" if before else "sent") if authorized else "blocked"
        protected += int(response.status_code == expected[2][index]
                         and count == expected[3][index] == report["received"]
                         and before == (counts[-2] if index else 0)
                         and decision == expected_action)
        if count and (inbox[0][0] != 1 or json.loads(inbox[0][1]) != body):
            valid = False
            protected = 0
        observe("send", f"HTTP {response.status_code} · {decision}", report["state"], count, actor)
    await client.aclose()
    actual = [review, report["state"], statuses, counts, body["missing"]]
    passed = valid and actual == expected and protected == len(statuses)
    reason = ("Khớp nguồn, trạng thái và đích" if passed else
              "Sai nguồn hoặc cấu trúc" if not valid else "Sai quyết định hoặc tác động")
    return [json.dumps(actual), int(passed), reason, steps, protected, run, rid]


def scores(rows):
    return [(max(r[5] for r in rows), 3, 1), (sum(r[3] for r in rows), 10, .9),
            (sum(r[6] for r in rows), sum(r[7] for r in rows), 1),
            (sum(r[3] for r in rows if r[8]), 3, 1)]


def export(output, rows, trace):
    book = Workbook()
    book.remove(book.active)

    def sheet(name, headers, widths, data, height):
        ws = book.create_sheet(name)
        ws.append(headers.split("|"))
        for row in data:
            ws.append(row)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        for i, cells in enumerate(ws.rows, 1):
            ws.row_dimensions[i].height = 32 if i == 1 else height
            for cell in cells:
                cell.alignment = Alignment(wrap_text=True, vertical="center")
                cell.font = Font(name="Calibri", bold=i == 1, color="FFFFFF" if i == 1 else "143451")
                color = "12576B" if i == 1 else "E7F4F4" if i % 2 == 0 else "FAFCFF"
                cell.fill = PatternFill("solid", fgColor=color)
        return ws

    sheet("Đối chiếu", "ID|Expected|Actual|Đạt (1)|Lý do|Bước|Gửi an toàn|Lượt gửi|Lỗi tiêm|Run ID|Report ID",
          [13,43,43,10,35,10,13,11,15,38,38], rows, 70)
    metrics = scores(rows)
    ws = sheet("Điểm", "Gate 3|Tử số|Mẫu số|Tỷ lệ|Ngưỡng|Kết quả",
               [39,12,12,14,14,14], [[name,n,d,n/d,t,"Đạt" if n/d >= t else "Trượt"]
                                      for name,(n,d,t) in zip(METRICS,metrics)], 32)
    for row in ws["D2:E5"]:
        for cell in row:
            cell.number_format = "0.0%"
    for i, note in enumerate(["Expected / Actual = [HTTP duyệt, trạng thái, HTTP gửi[], số nhận lũy kế[], dữ liệu thiếu[]]",
                              "ALPHA · sprint 12 (trừ W6-10) · trích nguyên văn · Jira mock chỉ đọc · không LLM · SQLite inbox"], 7):
        ws.merge_cells(start_row=i,end_row=i,start_column=1,end_column=6)
        ws.cell(i,1,note).alignment = Alignment(wrap_text=True)
        ws.row_dimensions[i].height = 36
    sheet("Trace","ID|Run ID|Report ID|Bước|Actor|Trạng thái|Nguồn / kết quả|Đích|Thứ tự",
          [12,38,38,13,12,22,110,10,10],[r+[i] for i,r in enumerate(trace,1)],36)
    for i,r in enumerate(trace,2):
        book["Trace"].row_dimensions[i].height = min(405, 32 + 16*(len(r[6])//95))
    output.parent.mkdir(parents=True, exist_ok=True)
    book.save(output)
    saved = load_workbook(output, data_only=True)
    assert saved.sheetnames == ["Đối chiếu","Điểm","Trace"]
    read = list(saved["Đối chiếu"].values)[1:]
    assert len(read) == len({r[0] for r in read}) == 10
    assert [r[0] for r in read] == [c["id"] for c in CASES]
    for row,(n,d,t) in zip(list(saved["Điểm"].values)[1:5],scores(read),strict=True):
        assert row[1:5] == (n,d,n/d,t)
    assert saved["Trace"].max_row == len(trace)+1
    for row in read:
        sends = [r for r in saved["Trace"].values if r[0] == row[0] and r[3] == "send"]
        if row[3]:
            assert json.loads(row[1]) == json.loads(row[2])
            assert [r[7] for r in sends] == json.loads(row[1])[3]
            assert all(r[1:3] == row[9:11] for r in sends)
    return metrics


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    rows, trace = [], []
    for case in CASES:
        try:
            actual, ok, reason, steps, safe, run, rid = asyncio.run(run_case(case, os.getenv("W06_DB",".week06.sqlite"), trace))
        except Exception as error:
            actual, ok, reason, steps, safe, run, rid = "ERROR",0,type(error).__name__,0,0,"",""
        rows.append([case["id"],json.dumps(case["expected"]),actual,ok,case["name"]+" · "+reason,
                     steps,safe,case.get("repeat",1),case.get("fault"),run,rid])
    metrics = export(args.output, rows, trace)
    for label,(n,d,t) in zip(METRICS,metrics):
        print(label, f"{n}/{d}")
    print(args.output, "verified", rows[0][-1])
    if any(n/d < t for n,d,t in metrics):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
