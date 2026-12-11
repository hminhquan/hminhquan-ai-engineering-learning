"""Ingest, search and evaluate the Week 3 document index."""

import argparse
import json
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from openai import OpenAI

from app.services import retrieval

ROOT = retrieval.ROOT
GOLD = ROOT / "data/evaluation/retrieval_gold.json"


def evaluate(connection, client, allowed_projects):
    cases = json.loads(GOLD.read_text(encoding="utf-8"))
    if {case["project_id"] for case in cases} - allowed_projects:
        raise PermissionError("Evaluation needs access to all projects in the gold set.")
    rows = []
    for case in cases:
        hits = retrieval.search(connection, client, case["question"], case["project_id"], allowed_projects)
        expected = set(case["relevant_doc_ids"])
        actual = {hit["doc_id"] for hit in hits}
        rows.append({
            "query_id": case["query_id"],
            "project_id": case["project_id"],
            "expected_doc_ids": sorted(expected),
            "retrieved": hits,
            "recall_at_5": len(expected & actual) / len(expected),
        })
    return {"model": retrieval.MODEL, "recall_at_5": sum(row["recall_at_5"] for row in rows) / len(rows), "queries": rows}


def main():
    load_dotenv(ROOT / ".env.local")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ingest")
    search = commands.add_parser("search")
    search.add_argument("--project", required=True)
    search.add_argument("--question", required=True)
    score = commands.add_parser("evaluate")
    score.add_argument("--output", type=Path, default=ROOT / "evidence/week-03/retrieval-eval.json")
    args = parser.parse_args()

    allowed_projects = {value.strip() for value in os.getenv("W03_ALLOWED_PROJECTS", "").split(",") if value.strip()}
    database_url = os.getenv("W03_DATABASE_URL", "postgresql://training:training@127.0.0.1:5432/aibootcamp")
    if not os.getenv("OPENAI_API_KEY"):
        parser.error("Set OPENAI_API_KEY in .env.local or the environment.")
    try:
        with psycopg.connect(database_url, autocommit=True) as connection, OpenAI(timeout=30) as client:
            if args.command == "ingest":
                # PGlite's socket server can retain prepared statements across clients.
                connection.prepare_threshold = None
                connection.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
                docs, chunks, embedded = retrieval.ingest(connection, client)
                print(f"Indexed {docs} documents and {chunks} chunks. Generated {embedded} embeddings.")
            elif args.command == "search":
                hits = retrieval.search(connection, client, args.question, args.project, allowed_projects)
                print(json.dumps(hits, ensure_ascii=False, indent=2))
            else:
                report = evaluate(connection, client, allowed_projects)
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(f"Recall@5: {report['recall_at_5']:.1%} on {len(report['queries'])} queries")
    except (PermissionError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
