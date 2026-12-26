"""Evaluate meeting notes and export a workbook for manual review."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment

ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "data/evaluation/meeting_notes_gold.json"
EVIDENCE = ROOT / "evidence/week-02"
FIELDS = ("decisions", "actions")
LABELS = ("Quyết định", "Việc cần làm")


def fetch_predictions(cases, url):
    import httpx

    with httpx.Client(base_url=url, timeout=40) as client, ThreadPoolExecutor(max_workers=3) as pool:
        def evaluate(case):
            try:
                response = client.post("/analyze-meeting", json={"meeting_text": case["input"]})
            except httpx.RequestError as error:
                print(f"{case['id']}: {type(error).__name__}", flush=True)
                return {"id": case["id"], "status": None, "result": {"error": type(error).__name__}}

            print(f"{case['id']}: HTTP {response.status_code}", flush=True)
            try:
                result = response.json()
            except ValueError:
                result = {"error": "Invalid JSON response", "body": response.text}
            return {"id": case["id"], "status": response.status_code, "result": result}

        return list(pool.map(evaluate, cases))


def append_text(sheet, values):
    """Keep source strings literal, including text that starts with '='."""
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"


def display_items(items):
    lines = []
    for index, item in enumerate(items, start=1):
        if isinstance(item, dict):
            owner = item["owner"] if item["owner"] is not None else "null"
            due_date = item["due_date"] if item["due_date"] is not None else "null"
            item = f"{item['action']} [owner={owner}, due_date={due_date}]"
        lines.append(f"{index}. {item}")
    return "\n".join(lines)


def export_workbook(cases, predictions, path, prediction_source):
    by_id = {row["id"]: row for row in predictions}
    case_ids = {case["id"] for case in cases}
    if len(by_id) != len(predictions) or by_id.keys() - case_ids:
        raise ValueError("Predictions contain duplicate or unknown case IDs.")

    book = Workbook()
    scores = book.active
    scores.title = "Điểm"
    review = book.create_sheet("Đối chiếu")
    notes = book.create_sheet("Biên bản")
    review.append(["Case", "Loại", "Danh sách chuẩn", "Danh sách API", "Số mục chuẩn",
                   "Số mục API", "TP (nhập)", "FP", "FN", "Trạng thái", "Ghi chú review"])
    notes.append(["Case", "Tiêu đề", "Nhóm", "HTTP", "Biên bản đầu vào", "Tóm tắt chuẩn",
                  "Tóm tắt API", "Ghi chú bộ chuẩn", "Ghi chú review", "Lỗi API"])

    unavailable = []
    for case in cases:
        prediction = by_id.get(case["id"], {})
        status = prediction.get("status")
        result = prediction.get("result")
        available = (
            status == 200 and isinstance(result, dict) and isinstance(result.get("summary"), str)
            and isinstance(result.get("decisions"), list)
            and all(isinstance(item, str) for item in result["decisions"])
            and isinstance(result.get("actions"), list)
            and all(isinstance(item, dict) and {"owner", "action", "due_date"} <= item.keys()
                    for item in result["actions"])
        )
        if not available:
            unavailable.append(case["id"])
        error = None if available else (
            json.dumps(result, ensure_ascii=False)[:32767] if prediction else "Thiếu dự đoán"
        )
        append_text(notes, [case["id"], case["title"], case["group"], status, case["input"],
                            case["expected"]["summary"], result["summary"] if available else None,
                            case.get("evaluation_notes"), None, error])

        for field, label in zip(FIELDS, LABELS):
            expected = case["expected"][field]
            predicted = result[field] if available else None
            append_text(review, [case["id"], label, display_items(expected),
                                 display_items(predicted) if available else None, len(expected),
                                 len(predicted) if available else None])
            row = review.max_row
            review[f"H{row}"] = f'=IF(J{row}="Đã chấm",F{row}-G{row},"")'
            review[f"I{row}"] = f'=IF(J{row}="Đã chấm",E{row}-G{row},"")'
            review[f"J{row}"] = (
                f'=IF(F{row}="","Thiếu đầu ra",IF(G{row}="","Chưa chấm",'
                f'IF(COUNT(G{row})=0,"TP sai",'
                f'IF(OR(G{row}<0,G{row}>MIN(E{row},F{row}),G{row}<>INT(G{row})),'
                '"TP sai","Đã chấm"))))'
            )

    scores.append(["Điểm trích xuất Week 02"])
    scores.append(["Nhập TP ở tab Đối chiếu. Nhập 0 nếu đã review và không có mục nào khớp."])
    scores.append(["Ghép mục theo nghĩa. Với việc cần làm, đối chiếu cả owner và due_date."])
    scores.append(["Điểm dùng các dòng đã chấm. n.a. nghĩa là chưa chấm hoặc mẫu số bằng 0."])
    scores.append(["Loại", "Dòng đã chấm", "Tổng dòng", "TP", "FP", "FN", "Precision", "Recall", "F1"])

    last = review.max_row
    kind_range = f"'Đối chiếu'!B2:B{last}"
    status_range = f"'Đối chiếu'!J2:J{last}"
    for row, label in enumerate(LABELS, start=6):
        scores.append([
            label,
            f'=COUNTIFS({kind_range},A{row},{status_range},"Đã chấm")',
            f'=COUNTIF({kind_range},A{row})',
            *(f'=SUMIFS(\'Đối chiếu\'!{column}2:{column}{last},'
              f'{kind_range},A{row},{status_range},"Đã chấm")' for column in "GHI"),
        ])
    scores.append(["Tổng", *(f"=SUM({column}6:{column}7)" for column in "BCDEF")])
    for row in range(6, 9):
        for column, formula in {
            "G": f"D{row}/(D{row}+E{row})",
            "H": f"D{row}/(D{row}+F{row})",
            "I": f"2*D{row}/(2*D{row}+E{row}+F{row})",
        }.items():
            scores[f"{column}{row}"] = f'=IF(B{row}=0,"n.a.",IFERROR({formula},"n.a."))'
            scores[f"{column}{row}"].number_format = "0.0%"
    scores.append([])
    scores.append(["Nguồn"])
    append_text(scores, [str(GOLD.relative_to(ROOT))])
    append_text(scores, [str(prediction_source)])

    for sheet, widths, wrapped in [
        (scores, [20, 15, 12, 8, 8, 8, 12, 12, 12], ""),
        (review, [10, 16, 48, 48, 15, 13, 12, 8, 8, 18, 26], "CDK"),
        (notes, [10, 25, 15, 8, 62, 40, 40, 35, 25, 40], "EFGHIJ"),
    ]:
        for column, width in zip("ABCDEFGHIJK", widths):
            sheet.column_dimensions[column].width = width
        for column in wrapped:
            for cell in sheet[column][1:]:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        if wrapped:
            sheet.freeze_panes = "A2"

    path.parent.mkdir(parents=True, exist_ok=True)
    with BytesIO() as data:
        book.save(data)
        with path.open("xb") as output:
            output.write(data.getbuffer())
    return unavailable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8002")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--output", type=Path, default=EVIDENCE / "predictions.json")
    source.add_argument("--from-json", type=Path, help="Read saved predictions without calling the API")
    parser.add_argument("--excel-output", type=Path, default=EVIDENCE / "meeting-notes-results.xlsx")
    args = parser.parse_args()
    prediction_source = args.from_json or args.output
    if args.excel_output.suffix.lower() != ".xlsx":
        parser.error("--excel-output must end in .xlsx.")
    if args.excel_output.resolve() == prediction_source.resolve():
        parser.error("Use different paths for the workbook and prediction JSON.")
    if args.excel_output.exists():
        parser.error(f"Workbook already exists at {args.excel_output}. Use --excel-output with a new path.")

    cases = json.loads(GOLD.read_text(encoding="utf-8"))
    if args.from_json:
        results = json.loads(args.from_json.read_text(encoding="utf-8"))
    else:
        results = fetch_predictions(cases, args.url)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", encoding="utf-8") as output:
            json.dump(results, output, indent=2, ensure_ascii=False)
            output.write("\n")

    unavailable = export_workbook(cases, results, args.excel_output, prediction_source)
    print(f"Workbook written to {args.excel_output}")
    if unavailable:
        raise SystemExit(f"No usable predictions for {', '.join(unavailable)}. See the workbook.")


if __name__ == "__main__":
    main()
