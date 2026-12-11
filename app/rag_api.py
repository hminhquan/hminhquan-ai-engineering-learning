"""Week 4 HTTP entry point for the training corpus."""

import json
import os
from secrets import compare_digest

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from openai import APIError, APITimeoutError, RateLimitError
from pydantic import ValidationError

from app.services import rag
from app.services.llm import InvalidModelResponse, MissingConfiguration

app = FastAPI(title="Grounded RAG")
bearer = HTTPBearer(auto_error=False)


def project_scope(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> set[str]:
    # Training configuration maps each opaque user token to its allowed projects.
    try:
        users = json.loads(os.getenv("W04_USER_SCOPES", "{}"))
        if not isinstance(users, dict) or any(
            not token or not isinstance(projects, list)
            or any(not isinstance(project, str) for project in projects)
            for token, projects in users.items()
        ):
            raise ValueError
    except ValueError:
        raise HTTPException(503, "Access configuration is invalid.") from None
    if credentials is not None:
        for token, projects in users.items():
            if compare_digest(token.encode(), credentials.credentials.encode()):
                return set(projects)
    raise HTTPException(401, "Valid credentials required.", headers={"WWW-Authenticate": "Bearer"})


@app.post("/ask", response_model=rag.AskResponse)
def ask(request: rag.AskRequest, allowed_projects: set[str] = Depends(project_scope)):
    if not request.question.strip():
        raise HTTPException(422, "Question must not be blank.")
    try:
        return rag.ask(request, allowed_projects)
    except PermissionError:
        raise HTTPException(403, "Project access denied.") from None
    except APITimeoutError:
        raise HTTPException(504, "Model request timed out.") from None
    except RateLimitError:
        raise HTTPException(429, "Model service is rate limited.") from None
    except (APIError, InvalidModelResponse, ValidationError):
        raise HTTPException(502, "Model service failed or returned invalid evidence.") from None
    except (MissingConfiguration, psycopg.Error):
        raise HTTPException(503, "RAG service is unavailable.") from None
