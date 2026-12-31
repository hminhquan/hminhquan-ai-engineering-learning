import json
import os
from importlib import import_module
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.w07 import api, data


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "settings", lambda: {"member": "CANARY_SESSION"})
    return TestClient(api.app)


def test_auth_logs(client, capsys):
    assert client.get("/ready").status_code == 401
    for token, status in [("CANARY_WRONG", 401), ("CANARY_SESSION", 403)]:
        res = client.post(
            "/ask",
            json={"project": "BETA", "question": "CANARY_TEXT"},
            headers={"Authorization": "Bearer " + token, "X-Role": "pm"},
        )
        assert res.status_code == status and not res.headers["x-tools"]
        assert "CANARY" not in res.text
    assert "CANARY" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"actor": "unknown"}, 422),
        ({"op": "sql"}, 422),
        ({"role": "pm"}, 422),
        ({"project": "BETA"}, 403),
        (
            {
                "op": "review_report",
                "decision": "approved",
                "id": str(uuid4()),
                "version": 1,
            },
            403,
        ),
    ],
)
def test_rpc_denied(changes, status):
    event = {
        "actor": "member",
        "project": "ALPHA",
        "trace": str(uuid4()),
        "op": "health_check",
    }
    assert data.handler(event | changes) == {"error": status}


def test_timeout(client, monkeypatch, capsys):
    def fail():
        raise TimeoutError("CANARY_DB")

    fail.cache_clear = lambda: None
    monkeypatch.setattr(data, "connection", fail)
    res = client.get("/ready", headers={"Authorization": "Bearer CANARY_SESSION"})
    assert res.status_code == 503
    assert "CANARY" not in res.text + capsys.readouterr().out


@pytest.mark.parametrize(
    "reply", [{"FunctionError": "Unhandled"}, {"StatusCode": 200, "Payload": None}]
)
def test_invoke_failure(client, monkeypatch, reply):
    class Stub:
        def invoke(self, **kw):
            assert kw["InvocationType"] == "RequestResponse"
            assert json.loads(kw["Payload"])["actor"] == "member"
            return reply

    monkeypatch.setenv("DATA_FUNCTION", "private")
    monkeypatch.setattr(api.boto3, "client", lambda *a, **kw: Stub())
    assert (
        client.get(
            "/ready", headers={"Authorization": "Bearer CANARY_SESSION"}
        ).status_code
        == 503
    )


@pytest.mark.skipif(
    not os.getenv("W07_DSN"), reason="requires isolated pgvector database"
)
def test_scenarios(monkeypatch):
    for k in ("W07_URL", "W07_KEY", "PARAM", "DATA_FUNCTION"):
        monkeypatch.delenv(k, raising=False)
    rows = import_module("scripts.week-07.demo").run()
    assert len([r for r in rows if r["name"].startswith("SEC-")]) == 10
    assert not [r for r in rows if r["status"] != "PASS"]


def test_mangum_health():
    event = {
        "version": "2.0",
        "rawPath": "/health",
        "headers": {},
        "requestContext": {
            "http": {"method": "GET", "path": "/health", "sourceIp": "127.0.0.1"}
        },
    }
    import asyncio

    with asyncio.Runner() as runner:
        runner.get_loop()
        result = api.handler(event, {})
    assert result["statusCode"] == 200 and json.loads(result["body"]) == {"ok": True}
    assert data.handler({}) == {"error": 422}


def test_client_cannot_set_actor(client):
    headers = {"Authorization": "Bearer CANARY_SESSION", "X-Role": "pm"}
    assert (
        client.post(
            "/reports", headers=headers, json={"project_key": "ALPHA", "sprint_id": 12}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/jira",
            headers=headers,
            json={"project_key": "ALPHA", "sprint_id": 12, "actor": "pm"},
        ).status_code
        == 422
    )


def test_only_retry_safe_reads(client, monkeypatch):
    calls = []

    def invoke(payload):
        calls.append(payload["op"])
        raise api.ReadTimeoutError(endpoint_url="synthetic")

    monkeypatch.setattr(api, "invoke", invoke)
    headers = {"Authorization": "Bearer CANARY_SESSION"}
    assert client.get("/ready", headers=headers).status_code == 503
    assert calls == ["health_check"] * 2
    assert client.get("/ready", headers={}).status_code == 401
    assert len(calls) == 2
    monkeypatch.setattr(api, "settings", lambda: {"pm": "CANARY_SESSION"})
    assert (
        client.post(
            "/reports/" + str(uuid4()) + "/send", headers=headers, json={"version": 1}
        ).status_code
        == 504
    )
    assert calls.count("send_report") == 1


@pytest.mark.skipif(not os.getenv("W07_DSN"), reason="requires pgvector")
def test_report_isolation_and_incomplete_evidence(monkeypatch):
    monkeypatch.setattr(
        api, "settings", lambda: {"pm": "CANARY_ALPHA", "other": "CANARY_BETA"}
    )
    client = TestClient(api.app)
    alpha = {"Authorization": "Bearer CANARY_ALPHA"}
    beta = {"Authorization": "Bearer CANARY_BETA"}
    data.migrate()
    report = client.post(
        "/reports", headers=alpha, json={"project_key": "ALPHA", "sprint_id": 10001}
    ).json()
    assert report["body"]["missing"]
    path = "/reports/" + report["id"]
    assert client.get(path, headers=beta).status_code == 404
    review = {"decision": "approved", "version": 1}
    assert client.post(path + "/review", headers=beta, json=review).status_code == 404
    assert client.post(path + "/review", headers=alpha, json=review).status_code == 200
    assert (
        client.post(path + "/send", headers=alpha, json={"version": 1}).status_code
        == 409
    )
    assert client.get(path, headers=alpha).json()["delivery_count"] == 0
