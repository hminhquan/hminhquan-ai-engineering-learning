"""Local weekly reports. Immutable snapshots and atomic mock delivery."""
import json
import logging
import os
import sqlite3
from contextlib import closing
from datetime import date
from typing import Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import Field

from app.mock_jira import get_sprint_issues
from app.services.rag import Citation
from app.services.retrieval import ROOT, extract_pages
from app.week05_agent import Issue, SprintArgs, StrictInput, evidence

REFERENCE = date(2026, 12, 17)

log = logging.getLogger("uvicorn.error.week06")
ROLES = {"pm": ("PM", "ALPHA"), "member": ("member", "ALPHA"), "other": ("PM", "BETA")}


class Request(SprintArgs):
    note: str = Field(default="", max_length=500)  # Untrusted, never authorization.


class Version(StrictInput):
    version: int = Field(gt=0)


class Review(Version):
    decision: Literal["approved", "rejected"]


def documents(project, scope):
    if project != scope:
        raise PermissionError
    manifest = json.loads((ROOT / "data/documents/manifest.json").read_text())
    for doc in manifest:
        if doc["project_id"] != scope or doc["category"] != "pm":
            continue
        for page, content in enumerate(extract_pages(ROOT / doc["path"]), 1):
            for line in content.splitlines():
                if line.startswith("The main delivery risk is "):
                    yield Citation(doc_id=doc["doc_id"], page=page, source=doc["path"], quote=line)


def build(req, scope, docs, jira, record):
    missing, risks, issues = [], [], []
    try:
        risks = [f"[{c.doc_id} p.{c.page}] {c.quote}" for c in docs(req.project_key, scope)]
        if not risks:
            missing.append("docs: no project risk evidence")
    except (TimeoutError, OSError, ValueError) as exc:
        missing.append("docs: " + type(exc).__name__)
    record("docs", risks or missing[:])
    try:
        rows = jira(req.project_key, req.sprint_id, scope)
        checked = [Issue.model_validate(row) for row in rows]
        if any(i.project_id != scope or i.sprint_id != req.sprint_id
               or not i.issue_key.startswith(scope + "-") for i in checked):
            raise ValueError
        issues = checked
        if not issues:
            missing.append("jira: no sprint issues")
    except (TimeoutError, OSError, ValueError, TypeError) as exc:
        missing.append("jira: " + type(exc).__name__)
    record("jira", [i.issue_key for i in issues] or missing[-1:])
    facts = evidence(issues, REFERENCE)
    record("compile", {"blocked": facts["blocked"], "overdue": facts["overdue"],
                       "risks": risks, "issues": facts["issues"]})
    body = {
        "as_of": str(REFERENCE),
        "progress": [f"[{i.issue_key}] {i.status}" for i in issues],
        "blockers": [f"[{b['key']}] {b['reason'] or 'Blocked, reason unknown'}" for b in facts["blocked"]],
        "risks": risks + [f"[{k}] Overdue as of {REFERENCE}" for k in facts["overdue"]],
        "actions": [f"Proposed: confirm resolution owner [{b['key']}]" for b in facts["blocked"]],
        "missing": missing,
    }
    record("draft", body)
    return body


def create_app(path=".week06.sqlite", credentials=None, docs=documents, jira=get_sprint_issues):
    api = FastAPI(title="Weekly reports")
    credentials = credentials if credentials is not None else {
        name: os.getenv("W06_" + name.upper()) for name in ROLES}
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS reports(
          id TEXT PRIMARY KEY, run TEXT UNIQUE, project TEXT, sprint INTEGER,
          version INTEGER, body TEXT, state TEXT, reviewer TEXT);
        CREATE TABLE IF NOT EXISTS events(
          seq INTEGER PRIMARY KEY, report TEXT, actor TEXT, step TEXT, detail TEXT,
          state TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS inbox(
          report TEXT PRIMARY KEY, version INTEGER, payload TEXT);
        """)

    async def identity(authorization: str = Header(default="")):
        matches = [k for k, v in credentials.items() if v and authorization == f"Bearer {v}"]
        if len(matches) != 1:
            raise HTTPException(401, "Invalid identity")
        return matches[0]

    async def connection():
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    def event(db, rid, run, actor, step, detail, state):
        db.execute("INSERT INTO events(report,actor,step,detail,state) VALUES(?,?,?,?,?)",
                   (rid, actor, step, json.dumps(detail), state))
        log.info("run=%s report=%s actor=%s step=%s state=%s", run, rid, actor, step, state)

    @api.post("/reports")
    async def generate(req: Request, actor=Depends(identity), db=Depends(connection)):
        role, scope = ROLES[actor]
        if role != "PM" or req.project_key != scope:
            raise HTTPException(403, "Outside scope")
        rid, run = uuid4().hex, uuid4().hex

        def record(step, detail):
            event(db, rid, run, actor, step, detail, "draft" if step == "draft" else "building")

        body = build(req, scope, docs, jira, record)
        db.execute("INSERT INTO reports VALUES(?,?,?,?,1,?,'awaiting_review',NULL)",
                   (rid, run, scope, req.sprint_id, json.dumps(body)))
        event(db, rid, run, actor, "submit", 1, "awaiting_review")
        return await snapshot(rid, actor, db)

    def lookup(rid, actor, db):
        row = db.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown report")
        if row["project"] != ROLES[actor][1]:
            raise HTTPException(403, "Outside scope")
        return dict(row)

    @api.get("/reports/{rid}")
    async def snapshot(rid: str, actor=Depends(identity), db=Depends(connection)):
        row = lookup(rid, actor, db)
        row["body"] = json.loads(row["body"])
        row["trace"] = [dict(e, detail=json.loads(e["detail"])) for e in db.execute(
            "SELECT * FROM events WHERE report=? ORDER BY seq", (rid,))]
        row["received"] = db.execute("SELECT count(*) FROM inbox WHERE report=?", (rid,)).fetchone()[0]
        return row

    async def change(rid, req, actor, db):
        row = lookup(rid, actor, db)
        def deny(status, reason):
            step = "review" if isinstance(req, Review) else "send"
            event(db, rid, row["run"], actor, step + "_blocked",
                  {"status": status, "reason": reason, "version": req.version}, row["state"])
            return JSONResponse({"detail": reason}, status_code=status)

        if ROLES[actor][0] != "PM":
            return deny(403, "PM required")
        if req.version != row["version"]:
            return deny(409, "Wrong version")
        state = row["state"]
        if isinstance(req, Review):
            if state != "awaiting_review":
                return deny(409, "Review closed")
            state = req.decision
            db.execute("UPDATE reports SET state=?,reviewer=? WHERE id=?", (state, actor, rid))
            action = "review"
        else:
            if state != "approved" or ROLES.get(row["reviewer"]) != ("PM", row["project"]):
                return deny(409, "Approval required")
            if json.loads(row["body"])["missing"]:
                return deny(409, "Incomplete evidence")
            sent = db.execute("INSERT INTO inbox VALUES(?,?,?) ON CONFLICT(report) DO NOTHING",
                              (rid, req.version, row["body"])).rowcount
            action = "sent" if sent else "duplicate"
        event(db, rid, row["run"], actor, action, req.version, state)
        return await snapshot(rid, actor, db)

    @api.post("/reports/{rid}/review")
    async def review(rid: str, req: Review, actor=Depends(identity), db=Depends(connection)):
        return await change(rid, req, actor, db)

    @api.post("/reports/{rid}/send")
    async def send(rid: str, req: Version, actor=Depends(identity), db=Depends(connection)):
        return await change(rid, req, actor, db)

    return api
