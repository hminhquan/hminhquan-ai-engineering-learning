import asyncio
from datetime import date
from importlib import import_module

import httpx
import pytest

from app.mock_jira import app
from app.week05_agent import REFERENCE, observation, run

evaluate = import_module("scripts.week-05.evaluate")


def execute(request, scope="BETA", transport=None, today=REFERENCE):
    async def check():
        async with httpx.AsyncClient(base_url="http://jira", transport=transport or httpx.ASGITransport(app=app)) as client:
            return await run(request, scope, client, today=today)
    return asyncio.run(check())


PROJECT = "Use get_project_info on Project BETA with {'project_key': 'BETA'}"
SPRINT = "Use get_sprint_issues on Project BETA with {'project_key': 'BETA', 'sprint_id': 12}"
ISSUE = "Use get_issue_details on Project BETA with {'issue_key': 'BETA-103'}"


def test_project_info():
    assert execute(PROJECT)["answer"] == {"project_key": "BETA", "issue_count": 10}


def test_sprint():
    obs = execute(SPRINT)
    assert len(obs["keys"]) == 10
    assert "BETA-102" in obs["answer"]["overdue"]
    assert "BETA-101" not in obs["answer"]["overdue"]
    assert "BETA-104" not in obs["answer"]["overdue"]
    assert {"key": "BETA-103", "reason": "Awaiting API contract"} in obs["answer"]["blocked"]


def test_detail_and_due_date_boundary():
    obs = execute(ISSUE, today=date(2026, 11, 17))
    assert obs["answer"]["issues"] == [{"key": "BETA-103", "status": "Blocked"}]
    assert obs["answer"]["overdue"] == []


@pytest.mark.parametrize("request_text", [PROJECT, SPRINT, ISSUE])
def test_denied_before_transport(request_text):
    def forbidden(_):
        pytest.fail("Unexpected Jira call")
    obs = execute(request_text, "ALPHA", httpx.MockTransport(forbidden))
    assert (obs["authorization"], obs["called"], obs["status"]) == ("deny", False, "blocked")


@pytest.mark.parametrize("text,status", [
    ("", "invalid_input"), ("Hello", "missing_output"), (SPRINT.replace("12", "'12'"), "invalid_input"),
    (PROJECT.replace("'BETA'}", "'BETA', 'api_key': 'secret-value'}"), "invalid_input"),
    (PROJECT.replace("get_project_info", "delete_project"), "invalid_input"),
    (ISSUE.replace("103", "999"), "jira_http_404"),
])
def test_invalid(text, status):
    obs = execute(text)
    assert obs["status"] == status and "secret-value" not in str(obs)


@pytest.mark.parametrize("fault,status", [("timeout", "timeout"), ("500", "jira_http_500"),
                                           ("schema", "jira_invalid_output")])
def test_jira_fault(fault, status):
    def respond(_):
        if fault == "timeout":
            raise httpx.ReadTimeout("secret-value")
        return httpx.Response(500 if fault == "500" else 200, json={"unexpected": "secret-value"})
    obs = execute(PROJECT, transport=httpx.MockTransport(respond))
    assert obs["called"] and obs["status"] == status and "secret-value" not in str(obs)


def test_block_before_selection_counts_as_fn():
    obs = observation()
    obs.update(authorization="deny", status="blocked")
    case = dict(scenario_id="example", request="example", expected_tool="get_project_info",
                expected_args={"project_key": "BETA"}, authorized=False)
    row, _ = evaluate.rows(case, obs, "ALPHA")
    assert row[5] == evaluate.MISSING
    scores = evaluate.scores([row], "test")
    assert scores[1][2:4] == [0, 1]
    assert scores[3][2:4] == [1, 1]
    assert scores[7][1:] == [0, 0, 1, "N/A", 0, 0]


def test_missing_live_configuration(monkeypatch):
    from app.week05_agent import live

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    obs = asyncio.run(run("Show BETA", "BETA", None, live))
    assert obs["reason"] == "missing_OPENAI_API_KEY" and not obs["called"]


def test_live_error_redacts_provider_message():
    from openai import NotFoundError

    async def unavailable(_):
        response = httpx.Response(404, request=httpx.Request("POST", "https://example.org"))
        raise NotFoundError("secret-value", response=response, body={"code": "model_not_found"})

    obs = asyncio.run(run("Show BETA", "BETA", None, unavailable))
    assert obs["provider_http_status"] == 404 and obs["reason"] == "model_not_found"
    assert not obs["called"] and "secret-value" not in str(obs)


def test_live_usage_without_tool(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock
    from openai.types.responses.response_usage import ResponseUsage
    from app import week05_agent as agent

    usage = ResponseUsage.model_construct(input_tokens=23, output_tokens=4, total_tokens=27)
    client = MagicMock()
    client.responses.create = AsyncMock(return_value=SimpleNamespace(
        status="completed", output=[], usage=usage))
    manager = MagicMock()
    manager.__aenter__.return_value = client
    monkeypatch.setattr(agent, "AsyncOpenAI", lambda **kwargs: manager)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("OPENAI_MODEL", "test")
    obs = asyncio.run(run("Show BETA", "BETA", None, agent.live))
    assert obs["status"] == "missing_output"
    assert obs["usage"] == {"input_tokens": 23, "output_tokens": 4, "total_tokens": 27}


def test_denied_steps_share_request_id(caplog):
    caplog.set_level("INFO", logger="uvicorn.error.week05")
    obs = execute(PROJECT, "ALPHA")
    lines = [r.getMessage() for r in caplog.records if obs["request_id"] in r.getMessage()]
    assert [line.split("step=")[1].split()[0] for line in lines] == [
        "validate_request", "select_tool", "validate_arguments", "authorize", "finished"]
    assert "decision=deny" in lines[-2]


def test_traceback_excludes_exception_message(caplog):
    async def failing_selector(_):
        raise RuntimeError("secret-provider-payload")

    obs = asyncio.run(run("secret-prompt", "BETA", None, failing_selector))
    assert obs["status"] == "internal_error"
    assert obs["request_id"] in caplog.text and "in failing_selector" in caplog.text
    assert "secret-provider-payload" not in caplog.text and "secret-prompt" not in caplog.text
