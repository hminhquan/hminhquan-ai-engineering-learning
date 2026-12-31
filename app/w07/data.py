"""Private RPC. IAM restricts the caller. Actor grants are never supplied as roles."""

import json
import os
import time
from functools import lru_cache
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

SCOPES = {"member": "ALPHA", "pm": "ALPHA", "other": "BETA"}
Vector = Annotated[list[float], Field(min_length=1536, max_length=1536)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Chunk(Strict):
    doc: str
    page: int
    pos: int
    source: str
    content: str = Field(max_length=12000)


class Embedded(Chunk):
    embedding: Vector


class Base(Strict):
    actor: Literal["member", "pm", "other"]
    project: Literal["ALPHA", "BETA"]
    trace: UUID


class Health(Base):
    op: Literal["health_check"]


class Search(Base):
    op: Literal["vector_search"]
    embedding: Vector
    mode: Literal["live", "mock"]


class Ingest(Base):
    op: Literal["ingest_chunks"]
    chunks: list[Embedded] = Field(min_length=1, max_length=100)
    mode: Literal["live", "mock"]


class Create(Base):
    sprint: int = Field(gt=0)
    op: Literal["create_report"]
    body: dict[str, str | list[str]]


class Report(Base):
    op: Literal["get_report", "send_report", "get_audit_history", "get_workflow_status"]
    id: UUID
    version: int = Field(gt=0, strict=True)


class Review(Report):
    op: Literal["review_report"]
    decision: Literal["approved", "rejected"]


RPC = TypeAdapter(
    Annotated[
        Health | Search | Ingest | Create | Report | Review, Field(discriminator="op")
    ]
)


class Count(Strict):
    count: int


class Hits(Strict):
    hits: list[Chunk]


class Snapshot(Strict):
    id: UUID
    run_id: UUID
    version: int
    state: Literal["approved", "rejected", "awaiting_review"]
    reviewer: str | None
    body: dict[str, str | list[str]]
    delivery_count: Literal[0, 1]
    audit: list[dict[str, str]]


class Failure(Strict):
    error: Literal[403, 404, 409, 422, 503]


def validate(op, result):
    model = {"health_check": Count, "ingest_chunks": Count, "vector_search": Hits}.get(
        op, Snapshot
    )
    return TypeAdapter(model | Failure).validate_python(result).model_dump(mode="json")


def log(trace, feature, start, retry_count=0, **fields):
    print(
        json.dumps(
            dict(
                timestamp=time.time(),
                environment=os.getenv("ENV", "local"),
                trace_id=str(trace),
                function=os.getenv("AWS_LAMBDA_FUNCTION_NAME", "local"),
                feature=feature,
                latency_ms=round((time.monotonic() - start) * 1000, 2),
                retry_count=retry_count,
                **fields,
            )
        ),
        flush=True,
    )


def connect(master=None):
    if not os.getenv("DB_HOST"):
        return psycopg.connect(
            os.environ["W07_DSN"],
            prepare_threshold=None,
            autocommit=True,
            row_factory=dict_row,
            connect_timeout=3,
        )
    import boto3

    host = os.environ["DB_HOST"]
    password = master or boto3.client("rds").generate_db_auth_token(
        DBHostname=host, Port=5432, DBUsername="mvp"
    )
    return psycopg.connect(
        host=host,
        dbname="mvp",
        user="bootstrap" if master else "mvp",
        password=password,
        sslmode="verify-full",
        sslrootcert="/opt/rds.pem",
        connect_timeout=3,
        autocommit=True,
        row_factory=dict_row,
    )


def migrate(master=None):
    # Release the reusable socket before DDL, including single-client local adapters.
    if connection.cache_info().currsize:
        connection().close()
        connection.cache_clear()
    from pathlib import Path

    with connect(master) as db, db.transaction():
        db.execute(Path(__file__).with_name("schema.sql").read_text())
        if master:
            db.execute("""DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='mvp') THEN CREATE ROLE mvp LOGIN; END IF; END $$;
   ALTER ROLE mvp CONNECTION LIMIT 4;
   GRANT rds_iam TO mvp;
   GRANT SELECT,INSERT,UPDATE ON w7_chunks,w7_reports TO mvp;
   GRANT SELECT,INSERT ON w7_events,w7_inbox TO mvp;
   GRANT USAGE ON SEQUENCE w7_events_seq_seq TO mvp;""")


@lru_cache(maxsize=1)
def connection():
    return connect()


lock = Lock()


def execute(db, q):
    db.execute("SET LOCAL statement_timeout='3500ms'")
    if q.op == "health_check":
        return db.execute(
            "SELECT count(*) AS count FROM w7_chunks WHERE project=%s", (q.project,)
        ).fetchone()
    if q.op == "ingest_chunks":
        with db.cursor() as c:
            for x in q.chunks:
                c.execute(
                    """INSERT INTO w7_chunks VALUES (%s,%s,%s,%s,%s,%s,%s::vector,%s)
   ON CONFLICT(project,doc,page,pos,mode) DO UPDATE SET content=excluded.content, embedding=excluded.embedding,source=excluded.source""",
                    (
                        q.project,
                        x.doc,
                        x.page,
                        x.pos,
                        x.source,
                        x.content,
                        json.dumps(x.embedding),
                        q.mode,
                    ),
                )
        return {"count": len(q.chunks)}
    if q.op == "vector_search":
        return {
            "hits": db.execute(
                """SELECT doc,page,pos,source,content FROM w7_chunks WHERE project=%s AND mode=%s ORDER BY embedding <=> %s::vector,doc,page,pos LIMIT 5""",
                (q.project, q.mode, json.dumps(q.embedding)),
            ).fetchall()
        }

    def event(step):
        db.execute(
            "INSERT INTO w7_events(report,actor,step,trace) VALUES(%s,%s,%s,%s)",
            (rid, q.actor, step, q.trace),
        )

    if q.op == "create_report":
        rid = uuid4()
        db.execute(
            "INSERT INTO w7_reports(id,project,run_id,version,body,state,reviewer,sprint) VALUES(%s,%s,%s,1,%s,'draft',NULL,%s)",
            (rid, q.project, uuid4(), json.dumps(q.body), q.sprint),
        )
        event("draft")
        db.execute("UPDATE w7_reports SET state='awaiting_review' WHERE id=%s", (rid,))
        event("awaiting_review")
    else:
        rid = q.id
        row = db.execute(
            "SELECT state,version,body,reviewer FROM w7_reports WHERE project=%s AND id=%s FOR UPDATE",
            (q.project, rid),
        ).fetchone()
        if not row:
            return {"error": 404}
        if row["version"] != q.version:
            return {"error": 409}
        if q.op == "review_report":
            if row["state"] != "awaiting_review":
                return {"error": 409}
            db.execute(
                "UPDATE w7_reports SET reviewer=%s,state=%s WHERE id=%s",
                (q.actor, q.decision, rid),
            )
            event(q.decision)
        if q.op == "send_report":
            if (
                row["state"] != "approved"
                or row["body"].get("missing", True)
                or row["reviewer"] == "member"
                or SCOPES.get(row["reviewer"]) != q.project
            ):
                event("send_blocked")
                return {"error": 409}
            if db.execute(
                "INSERT INTO w7_inbox SELECT id,version,body FROM w7_reports WHERE id=%s ON CONFLICT DO NOTHING RETURNING report",
                (rid,),
            ).fetchone():
                event("sent")
    result = db.execute(
        "SELECT id,run_id,version,body,state,reviewer,(SELECT count(*) FROM w7_inbox WHERE report=id) delivery_count FROM w7_reports WHERE id=%s",
        (rid,),
    ).fetchone()
    result["audit"] = db.execute(
        "SELECT actor,step,trace::text,at::text FROM w7_events WHERE report=%s ORDER BY seq",
        (rid,),
    ).fetchall()
    return result


def handler(event, context=None):
    start = time.monotonic()
    if (
        isinstance(event, dict)
        and set(event) in ({"bootstrap_password"}, {"bootstrap_password", "snapshot"})
        and os.getenv("DB_HOST")
    ):
        try:
            if (
                not isinstance(event["bootstrap_password"], str)
                or not event["bootstrap_password"]
            ):
                return {"error": 403}
            migrate(event["bootstrap_password"])
            if "snapshot" in event:
                with connect(event["bootstrap_password"]) as db, db.transaction():
                    restore(db, event["snapshot"])
            return {"ok": True}
        except Exception:  # noqa: BLE001 - sanitize at trust boundary
            return {"error": 503}
    try:
        q = RPC.validate_python(event)
    except ValueError:
        log(uuid4(), "invalid_operation", start, status=422, authorization="deny")
        return {"error": 422}
    result = {"error": 403}
    allowed = SCOPES[q.actor] == q.project and (
        q.actor != "member"
        or q.op
        not in ("review_report", "ingest_chunks", "create_report", "send_report")
    )
    if allowed:
        with lock:
            try:
                db = connection()
                with db.transaction():
                    result = validate(q.op, execute(db, q))
            except Exception:  # noqa: BLE001 - sanitize at trust boundary
                connection.cache_clear()
                result = {"error": 503}
    log(
        q.trace,
        q.op,
        start,
        request_id=getattr(context, "aws_request_id", str(q.trace)),
        authorization="allow" if allowed else "deny",
        status=result.get("error", 200),
        run_id=result.get("run_id"),
        delivery_count=result.get("delivery_count"),
        approval=result.get("state"),
    )
    return result


def restore(db, snapshot):
    """Admin-only transactional import. Never replay deliveries."""
    added = set()
    for r in snapshot["reports"]:
        if r["project"] not in SCOPES.values() or (
            r["reviewer"]
            and (r["reviewer"] == "member" or SCOPES.get(r["reviewer"]) != r["project"])
        ):
            raise ValueError
        if db.execute(
            """INSERT INTO w7_reports(id,project,run_id,version,body,state,reviewer,sprint)
   VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING RETURNING id""",
            (
                r["id"],
                r["project"],
                r["run"],
                r["version"],
                r["body"],
                r["state"],
                r["reviewer"],
                r["sprint"],
            ),
        ).fetchone():
            added.add(r["id"])
    for e in snapshot["events"]:
        if e["report"] in added:
            db.execute(
                "INSERT INTO w7_events(report,actor,step,trace,at,detail,state) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (
                    e["report"],
                    e["actor"],
                    e["step"],
                    uuid4(),
                    e["at"],
                    e["detail"],
                    e["state"],
                ),
            )
    for i in snapshot["inbox"]:
        if (
            i["report"] in added
            and not db.execute(
                """INSERT INTO w7_inbox SELECT id,version,body FROM w7_reports WHERE id=%s AND state='approved' AND version=%s AND body=%s::jsonb RETURNING report""",
                (i["report"], i["version"], i["payload"]),
            ).fetchone()
        ):
            raise ValueError
