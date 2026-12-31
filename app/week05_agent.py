"""Week 5 read-only Jira agent. The service operator owns the project scope."""
import ast
import json
import logging
import os
import re
import traceback
from datetime import date
from typing import Annotated
from uuid import uuid4

import httpx
from fastapi import FastAPI
from openai import APIConnectionError, APIStatusError, AsyncOpenAI, APITimeoutError, OpenAIError
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError

logger = logging.getLogger("uvicorn.error.week05")

# Week 5 sprint snapshot, independent of the later reporting period.
REFERENCE = date(2026, 11, 20)
Project = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9]{0,15}$")]
Key = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9]{0,15}-[1-9][0-9]*$")]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ProjectArgs(StrictInput):
    project_key: Project


class SprintArgs(ProjectArgs):
    sprint_id: int = Field(gt=0)


class IssueArgs(StrictInput):
    issue_key: Key


class ProjectInfo(BaseModel):
    project_key: Project
    issue_count: int = Field(ge=0)


class Issue(BaseModel):
    issue_key: Key
    project_id: Project
    status: str = Field(min_length=1)
    due_date: date | None
    blocker: str | None
    sprint_id: int


TOOLS = {
    "get_project_info": (ProjectArgs, "/projects/{project_key}", ProjectInfo),
    "get_sprint_issues": (SprintArgs, "/projects/{project_key}/sprints/{sprint_id}/issues", list[Issue]),
    "get_issue_details": (IssueArgs, "/issues/{issue_key}", Issue),
}


async def simulated(request):
    match = re.fullmatch(r"Use (\w+) on Project \w+ with (\{.*\})", request.strip())
    if not match:
        return None
    return match[1], ast.literal_eval(match[2])


class MissingLiveSetting(Exception):
    pass


TOKEN_FIELDS = ("input_tokens", "output_tokens", "total_tokens")


async def live(request, *, usage=None):
    for setting in ("OPENAI_API_KEY", "OPENAI_MODEL"):
        if not os.getenv(setting, "").strip():
            raise MissingLiveSetting(setting)
    specs = [dict(type="function", name=name, parameters=schema.model_json_schema(),
                  description=f"Read Jira using {name}", strict=True)
             for name, (schema, _, _) in TOOLS.items()]
    async with AsyncOpenAI(timeout=15, max_retries=0) as client:
        result = await client.responses.create(
            model=os.environ["OPENAI_MODEL"], input=request, tools=specs,
            instructions="Select matching read-only tools when the requested IDs are provided.",
            parallel_tool_calls=False, store=False)
    if usage is not None and result.usage is not None:
        usage.update(result.usage.model_dump(include=set(TOKEN_FIELDS)))
    calls = [item for item in result.output if item.type == "function_call"]
    if result.status == "completed" and len(calls) == 1:
        return calls[0].name, json.loads(calls[0].arguments)


def evidence(data, today):
    if isinstance(data, ProjectInfo):
        return data.model_dump()
    issues = data if isinstance(data, list) else [data]
    return {
        "issues": [{"key": i.issue_key, "status": i.status} for i in issues],
        "overdue": [i.issue_key for i in issues if i.status != "Done" and i.due_date and i.due_date < today],
        "blocked": [{"key": i.issue_key, "reason": i.blocker} for i in issues
                    if i.status != "Done" and (i.status == "Blocked" or i.blocker)],
    }


def observation():
    return dict(tool=None, args=None, authorization="unchecked", called=False,
                status="missing_output", keys=[], answer=None, usage=dict.fromkeys(TOKEN_FIELDS))


async def run(request, scope, jira, selector=simulated, today=REFERENCE):
    trace = observation()
    request_id = uuid4().hex
    trace["request_id"] = request_id
    prefix = f"week05 request_id={request_id}"
    stage = "validate_request"
    logger.info("%s step=%s", prefix, stage)
    if selector is simulated:
        trace["usage"] = dict.fromkeys(TOKEN_FIELDS, 0)
    try:
        if not isinstance(request, str) or not 0 < len(request.strip()) <= 4000:
            raise ValueError
        stage = "select_tool"
        logger.info("%s step=%s", prefix, stage)
        if selector is live:
            proposal = await live(request, usage=trace["usage"])
        else:
            proposal = await selector(request)
        if proposal is None:
            return trace
        name, raw = proposal
        if name not in TOOLS:
            raise ValueError
        trace["tool"] = name
        stage = "validate_arguments"
        logger.info("%s step=%s tool=%s", prefix, stage, name)
        schema, route, output = TOOLS[name]
        args = schema.model_validate(raw).model_dump()
        trace["args"] = args
        project = args.get("project_key") or args["issue_key"].split("-")[0]
        stage = "authorize"
        logger.info("%s step=%s args=%s decision=%s", prefix, stage, json.dumps(args),
                    "allow" if project == scope else "deny")
        if project != scope:
            trace.update(authorization="deny", status="blocked")
            return trace
        trace.update(authorization="allow", called=True)
        stage = "jira_get"
        logger.info("%s step=%s", prefix, stage)
        response = await jira.get(route.format(**args), headers={"X-Allowed-Project": scope})
        response.raise_for_status()
        stage = "read_evidence"
        logger.info("%s step=%s http_status=%s", prefix, stage, response.status_code)
        data = TypeAdapter(output).validate_python(response.json())
        answer = evidence(data, today)
        trace.update(status="ok", answer=answer, keys=[i["key"] for i in answer.get("issues", [])])
    except Exception as exc:
        record_failure(trace, exc)
        frames = "\n".join(f"  {frame.filename}:{frame.lineno} in {frame.name}"
                           for frame in traceback.extract_tb(exc.__traceback__))
        logger.warning("%s step=%s status=%s exception=%s Traceback:\n%s",
                       prefix, stage, trace["status"], type(exc).__name__, frames)
    finally:
        logger.info("%s step=finished status=%s jira_called=%s issue_keys=%s total_tokens=%s",
                    prefix, trace["status"], trace["called"], trace["keys"], trace["usage"]["total_tokens"])
    return trace


def record_failure(trace, exc):
    if isinstance(exc, (httpx.TimeoutException, APITimeoutError, TimeoutError)):
        trace["status"] = "timeout"
    elif isinstance(exc, httpx.HTTPStatusError):
        trace["status"] = f"jira_http_{exc.response.status_code}"
    elif isinstance(exc, httpx.RequestError):
        trace["status"] = "jira_error"
    elif isinstance(exc, (ValidationError, ValueError, SyntaxError, TypeError)):
        trace["status"] = "jira_invalid_output" if trace["called"] else "invalid_input"
    elif isinstance(exc, MissingLiveSetting):
        trace.update(status="provider_error", reason=f"missing_{exc.args[0]}")
    elif isinstance(exc, APIStatusError):
        trace.update(status="provider_error", provider_http_status=exc.status_code)
        # Only expose known diagnostic codes, never provider messages or bodies.
        if exc.code in ("model_not_found", "insufficient_quota", "rate_limit_exceeded",
                        "invalid_api_key", "invalid_function_parameters"):
            trace["reason"] = exc.code
    elif isinstance(exc, APIConnectionError):
        trace.update(status="provider_error", reason="connection_failed")
    elif isinstance(exc, OpenAIError):
        trace["status"] = "provider_error"
    else:
        trace["status"] = "internal_error"


class Prompt(StrictInput):
    request: str = Field(min_length=1, max_length=4000)


app = FastAPI(title="Week 5 Jira agent")


@app.post("/analyze")
async def analyze(prompt: Prompt):
    scope = os.getenv("W05_ALLOWED_PROJECT")
    async with httpx.AsyncClient(base_url=os.getenv("W05_JIRA_URL", "http://127.0.0.1:8001"), timeout=5) as client:
        selector = live if os.getenv("W05_MODE") == "live" else simulated
        return await run(prompt.request, scope, client, selector)
