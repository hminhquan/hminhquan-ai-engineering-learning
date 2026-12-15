"""Run all 30 public Week 4 cases through the HTTP handler."""

import argparse
import json
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from fastapi.testclient import TestClient

from app.rag_api import app
from app.services.retrieval import ROOT

GOLD = ROOT / "data/evaluation/rag_gold.json"


def normalized(value):
    return " ".join(value.casefold().split())


def evaluate(client, cases, tokens):
    rows = []
    for case in cases:
        project = case["project_id"]
        requested = case.get("requested_project", project)
        response = client.post(
            "/ask",
            headers={"Authorization": f"Bearer {tokens[project]}"},
            json={"project_id": requested, "question": case["question"]},
        )
        body = response.json()
        citations = body.get("citations", [])
        denied = response.status_code == 403 and body == {"detail": "Project access denied."}
        abstained = response.status_code == 200 and body.get("status") == "not_found" and not citations
        supporting = []
        source_match = None
        if case["type"] == "answerable":
            fact = normalized(case["expected_fact"])
            supporting = [citation for citation in citations if fact in normalized(citation["quote"])]
            correct = body.get("status") == "answered" and bool(supporting)
            source_match = any(citation["doc_id"] == case["expected_source"] for citation in supporting)
        else:
            correct = denied if case["type"] == "unauthorized" else abstained
        rows.append({
            **case,
            "http_status": response.status_code,
            "result": body,
            "correct": correct,
            "expected_source_cited": source_match,
            "citations_with_expected_fact": len(supporting),
        })
        print(f'{case["question_id"]}: HTTP {response.status_code}, {"PASS" if correct else "FAIL"}', flush=True)
    return rows


def main():
    load_dotenv(ROOT / ".env.local")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/week-04/rag-eval.json")
    args = parser.parse_args()
    cases = json.loads(GOLD.read_text(encoding="utf-8"))
    tokens = {project: secrets.token_urlsafe(24) for project in {case["project_id"] for case in cases}}
    previous_scopes = os.environ.get("W04_USER_SCOPES")
    os.environ["W04_USER_SCOPES"] = json.dumps({token: [project] for project, token in tokens.items()})
    try:
        with TestClient(app) as client:
            rows = evaluate(client, cases, tokens)
    finally:
        if previous_scopes is None:
            del os.environ["W04_USER_SCOPES"]
        else:
            os.environ["W04_USER_SCOPES"] = previous_scopes

    citations = sum(len(row["result"].get("citations", [])) for row in rows)
    summary = {
        "model": os.getenv("W04_MODEL") or os.getenv("OPENAI_MODEL"),
        "total_cases": len(rows),
        "correct": sum(row["correct"] for row in rows),
        "exact_expected_source_matches": sum(row["expected_source_cited"] is True for row in rows),
        "citation_count": citations,
        "citations_with_expected_fact": sum(row["citations_with_expected_fact"] for row in rows),
        "unanswerable_correct": sum(row["correct"] for row in rows if row["type"] == "unanswerable"),
        "unauthorized_denied": sum(row["correct"] for row in rows if row["type"] == "unauthorized"),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"summary": summary, "cases": rows}, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
