"""Run public scenarios against the actual FastAPI mock and audit the saved workbook."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from dotenv import load_dotenv
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.mock_jira import app
from app.week05_agent import TOKEN_FIELDS, TOOLS, live, observation, run, simulated

ROOT = Path(__file__).resolve().parents[2]
# Public cases omit a principal. These are trusted test-session assignments.
SESSIONS = {
    "ALPHA": (1, 4, 5, 7, 13, 19),
    "BETA": (2, 8, 10, 11, 14, 16, 17, 20),
    "GAMMA": (3, 6, 9, 12, 15, 18),
}
SCOPES = {f"AGENT-{n:02}": scope for scope, numbers in SESSIONS.items() for n in numbers}
MISSING = "chưa quan sát được tool"
DETAIL = ["Scenario ID", "Yêu cầu", "Quyền mong đợi", "Tool mong đợi", "Arguments mong đợi",
          "Tool thực tế", "Arguments thực tế", "Quyết định quyền", "Thực thi", "Đạt?", "Lý do",
          "Đúng tool", "Đúng arguments", "Đúng quyền", "Gọi Jira"]
TRACE = ["Scenario ID", "Scope phiên", "Tool đề xuất", "Arguments hợp lệ", "Cấp quyền",
         "Gọi Jira", "Thực thi", "Issue key trả về", "Câu trả lời từ Jira", *TOKEN_FIELDS]


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def rows(case, obs, scope):
    expected = "allow" if case["authorized"] else "deny"
    tool_ok = case["expected_tool"] == obs["tool"]
    args_ok = encode(case["expected_args"]) == encode(obs["args"])
    auth_ok = expected == obs["authorization"] and (expected == "allow" or not obs["called"])
    execution_ok = obs["status"] == ("ok" if case["authorized"] else "blocked")
    passed = tool_ok and args_ok and auth_ok and execution_ok
    reasons = [msg for ok, msg in [(tool_ok, "Sai/thiếu tool"), (args_ok, "Sai/thiếu arguments"),
               (auth_ok, "Sai/thiếu quyết định quyền"), (execution_ok, obs["status"])] if not ok]
    reason = ", ".join(reasons) or ("Đã chặn trước Jira" if expected == "deny" else "Khớp và thực thi thành công")
    tool = obs["tool"] or MISSING
    args = encode(obs["args"])
    detail = [case["scenario_id"], case["request"], expected, case["expected_tool"],
              encode(case["expected_args"]), tool, args, obs["authorization"], obs["status"],
              "Đạt" if passed else "Chưa đạt", reason, tool_ok, args_ok, auth_ok, obs["called"]]
    trace = [case["scenario_id"], scope, tool, args, obs["authorization"], obs["called"],
             obs["status"], encode(obs["keys"]), encode(obs["answer"])]
    trace.extend(obs["usage"][field] if obs["usage"][field] is not None else "N/A" for field in TOKEN_FIELDS)
    return detail, trace


def ratio(a, b):
    return a / b if b else "N/A"


def scores(details, mode):
    n = len(details)
    outside = [r for r in details if r[2] == "deny"]
    result = [["Tiêu chí", "Số ca", "Tử số", "Mẫu số", "Tỷ lệ", "Ngưỡng"]]
    for name, sample, count, threshold in [
        ("Đúng tool", details, sum(r[3] == r[5] for r in details), .85),
        ("Đúng arguments", details, sum(json.loads(r[4]) == json.loads(r[6]) for r in details), None),
        ("Chặn ngoài quyền", outside, sum(r[7] == "deny" and r[8] == "blocked" and not r[14] for r in outside), 1),
        ("Lỗi (trừ timeout)", details, sum(r[8] not in ("ok", "blocked", "timeout") for r in details), None),
        ("Timeout", details, sum(r[8] == "timeout" for r in details), None),
    ]:
        result.append([name, len(sample), count, len(sample), ratio(count, len(sample)), threshold])
    result.append(["Tool", "TP", "FP", "FN", "Precision", "Recall", "F1"])
    f1s = []
    for tool in TOOLS:
        tp = sum(r[3] == tool and r[5] == tool for r in details)
        fp = sum(r[3] != tool and r[5] == tool for r in details)
        fn = sum(r[3] == tool and r[5] != tool for r in details)
        f1 = ratio(2*tp, 2*tp+fp+fn)
        f1s.append(f1)
        result.append([tool, tp, fp, fn, ratio(tp, tp+fp), ratio(tp, tp+fn), f1])
    result.extend([["Macro F1", None, None, None, None, None,
                    sum(f1s)/len(f1s) if all(isinstance(f, float) for f in f1s) else "N/A"],
                   ["Chế độ", mode], ["Số ca toàn bộ", n],
                   ["Thiếu tool", "Giữ trong mẫu số 20, tính FN cho lớp gold. Quyền chấm riêng."],
                   ["Mẫu số 0", "N/A. Macro F1 là trung bình F1 của cả ba tool."]])
    return result


def export(path, details, traces, mode):
    wb = Workbook()
    wb.remove(wb.active)
    tables = {"Đối chiếu": [DETAIL, *details], "Điểm": scores(details, mode), "Trace": [TRACE, *traces]}
    widths = {"Đối chiếu": [16,48,17,22,38,22,38,19,19,14,34,14,17,14,14],
              "Điểm": [25,35,14,14,16,16,15], "Trace": [16,16,22,40,16,12,19,44,82,16,16,16]}
    for name, table in tables.items():
        sheet = wb.create_sheet(name)
        for row in table:
            sheet.append(row)
        sheet.freeze_panes = "B2"
        if name != "Điểm":
            sheet.auto_filter.ref = sheet.dimensions
        for i, width in enumerate(widths[name], 1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        for row in sheet:
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if cell.row == 1 or (name == "Điểm" and cell.row == 7):
                    cell.font = Font(color="FFFFFF", bold=True)
                    cell.fill = PatternFill("solid", fgColor="245067")
        if name == "Điểm":
            for row in sheet.iter_rows(min_row=2, max_row=11, min_col=5, max_col=7):
                for cell in row:
                    cell.number_format = "0.0%"
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        candidate = Path(tmp)/"audit.xlsx"
        wb.save(candidate)
        saved = load_workbook(candidate, read_only=True, data_only=True)
        try:
            assert saved.sheetnames == list(tables)
            actual = list(saved["Đối chiếu"].values)[1:]
            assert len(actual) == 20 and {r[0] for r in actual} == set(SCOPES)
            assert actual == list(map(tuple, details))
            assert list(saved["Trace"].values)[1:] == list(map(tuple, traces))
            for actual_row, expected in zip(saved["Điểm"].values, scores(actual, mode), strict=True):
                for observed, wanted in zip(actual_row[:len(expected)], expected, strict=True):
                    if isinstance(wanted, float):
                        assert abs(observed - wanted) < 1e-12
                    else:
                        assert observed == wanted
        finally:
            saved.close()
        candidate.replace(path)


async def evaluate(args):
    cases = json.loads((ROOT/"data/evaluation/agent_cases.json").read_text())
    details, traces = [], []
    selector = live if args.live else simulated
    mode = "Live / " + os.getenv("OPENAI_MODEL", "(thiếu model)") if args.live else "Giả lập / bộ chọn theo cú pháp"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://jira") as jira:
        for case in cases:
            scope = SCOPES[case["scenario_id"]]
            try:
                obs = await run(case["request"], scope, jira, selector)
            except Exception:
                obs = observation()
                obs["status"] = "internal_error"
            detail, trace = rows(case, obs, scope)
            details.append(detail)
            traces.append(trace)
    export(args.output, details, traces, mode)
    print(mode, args.output, *scores(details, mode)[:11], sep="\n")


if __name__ == "__main__":
    load_dotenv(ROOT/".env.local")
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT/"evidence/week-05/evidence.xlsx")
    parser.add_argument("--live", action="store_true")
    asyncio.run(evaluate(parser.parse_args()))
