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


def test_cd_probe_is_private_and_read_only(monkeypatch, capsys):
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setattr(
        api, "settings", lambda: {"member": "CANARY_ONE", "pm": "CANARY_TWO"}
    )
    calls = []
    monkeypatch.setattr(api, "invoke", lambda q: calls.append(q) or {"count": 1})
    monkeypatch.setattr(api, "_http", lambda event, context: "HTTP")
    event = {"staging_probe": "ready"}
    assert api.handler({"body": json.dumps(event)}, {}) == "HTTP"
    assert api.handler(event | {"op": "send_report"}, {}) == "HTTP"
    result = api.handler(event, {})
    assert result == {"ok": True, "trace": calls[0]["trace"]}
    assert calls == [
        {
            "op": "health_check",
            "actor": "member",
            "project": "ALPHA",
            "trace": result["trace"],
        }
    ]
    assert "CANARY" not in capsys.readouterr().out
    monkeypatch.setattr(api, "invoke", lambda q: {"error": 503})
    assert api.handler(event, {})["ok"] is False
    monkeypatch.delenv("ENV")
    assert api.handler(event, {}) == "HTTP"


@pytest.mark.parametrize("fail", ["none", "second", "verify"])
def test_cd_image_release_and_rollback(monkeypatch, fail):
    cd = import_module("scripts.week-07.deploy")
    old = cd.REPO + "sha256:" + "0" * 64
    new = cd.REPO + "sha256:" + "1" * 64
    images = {cd.DATA: old, cd.APP: old}
    calls = []

    def update(name, image, revision):
        assert revision == images[name]
        if name == cd.APP and fail == "second":
            raise RuntimeError("second")
        calls.append(name)
        images[name] = image

    def verify():
        assert set(images.values()) == {new}
        if fail == "verify":
            raise RuntimeError("verify")
        return "trace"

    monkeypatch.setattr(cd, "snapshot", lambda name: (images[name], images[name]))
    monkeypatch.setattr(cd, "update", update)
    monkeypatch.setattr(cd, "wait", lambda name, image: None)
    monkeypatch.setattr(cd, "verify", verify)
    with pytest.raises(ValueError):
        cd.deploy("other:latest")
    if fail == "none":
        assert cd.deploy(new) == "trace"
        assert cd.deploy(new) == "trace"
        assert calls == [cd.DATA, cd.APP]
    else:
        with pytest.raises(RuntimeError, match=fail):
            cd.deploy(new)
        assert set(images.values()) == {old}
