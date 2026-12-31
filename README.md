# AI Engineering Fast-Track V12 – Member Starter Kit

Companion to `TMA_AI_Engineering_Fast_Track_Member_Package_v12_Self_Learning_Ready.pptx`.
This repository combines the starter fixtures with weekly assignment implementations.

## Quick start (macOS / Linux / Windows PowerShell equivalent)
1. Install **Python 3.11+**, Git and Docker; use an isolated training environment.
2. `python -m venv .venv` then activate the environment.
3. `pip install -r requirements.txt`.
4. `python scripts/smoke_test.py` — expected output ends with **PASS**.
5. `pytest -q tests/test_mock_jira.py` — expected **3 passed**.
6. `uvicorn app.mock_jira:app --reload --port 8001`; visit `http://127.0.0.1:8001/docs`.
7. Example read-only call: `curl -H 'X-Allowed-Project: ALPHA' http://127.0.0.1:8001/projects/ALPHA/sprints/12/issues`.
8. For W3, run `docker compose up -d db` and use pgvector. Your implementation should add the ingestion pipeline.

### Resource map
- `data/documents/`: 15 synthetic documents plus manifest (5 requirements, 5 technical, 5 PM)
- `data/jira/issues.json`: 30 sample issue records for Projects ALPHA/BETA/GAMMA
- `data/evaluation/`: 20 labeled issue cases, 20 retrieval queries, 30 RAG cases, 20 agent scenarios, 10 security cases
- `app/mock_jira.py`: working read-only mock Jira API for W5 onward
- `scripts/evaluate_issue_classifier.py`: scoring harness; supply CSV with headers `issue_id,predicted_category,predicted_priority`
- `evidence/weekly_pr_template.md`: required PR/evidence structure
- `assignments/`: weekly handoff instructions; slide deck contains full requirements and PASS criteria

## Safety and limitations
- **TRAINING FIXTURES ONLY.** Do not copy real customer data into model APIs without written approval.
- Mock authorization via `X-Allowed-Project` is **not suitable for production**. Replace with identity, authentication and server-side authorization in W7.
- LLM responses are nondeterministic; test using consistent model configuration, recorded prompt versions and human-reviewed evaluations.
- Hidden mentor assessment fixtures must remain **separate from this member-facing kit**.
- The `requirements.txt` pins broad compatible release families; AI Lead should lock tested versions before program rollout.
- No company-specific Git URL, API credentials, staging URLs or mentor contacts are invented. AI Lead must fill those in during kickoff.

## Week 2 meeting notes API

From the repository root, create a virtual environment and install the dependencies.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Set `OPENAI_API_KEY` and `OPENAI_MODEL` in the ignored `.env.local` file. The evaluation uses `gpt-6-luna`. Start the API from the repository root.

```bash
.venv/bin/python -m uvicorn app.main:app --port 8002 --env-file .env.local
```

Open [Swagger UI](http://127.0.0.1:8002/docs) or send a request from a second terminal.

```bash
curl -sS http://127.0.0.1:8002/analyze-meeting \
  -H 'Content-Type: application/json' \
  -d '{"meeting_text":"The team agreed to update the onboarding guide. Linh will draft the update. No deadline was agreed."}'
```

The response has a summary, a list of decisions and a list of actions. Each action has an owner, task and due date. Missing owners or deadlines are returned as JSON `null`.

```json
{
  "summary": "The team agreed to update the onboarding guide.",
  "decisions": ["Update the onboarding guide."],
  "actions": [
    {"owner": "Linh", "action": "Draft the update", "due_date": null}
  ]
}
```

Run the API tests and capture live predictions for the 20 labeled synthetic cases.

```bash
.venv/bin/python -m pytest -q tests/test_meeting_api.py
.venv/bin/python scripts/week-02/evaluate_meetings.py
```

The evaluation script writes `evidence/week-02/predictions.json`. Use a separate output path with `--output` to keep an existing run.

## Week 3 semantic search

Install the Python dependencies in `.venv` and start the PostgreSQL service with
`docker compose up -d db`. Set `OPENAI_API_KEY` in the ignored `.env.local`.
The CLI uses the local training database from Docker Compose by default.
Set `W03_DATABASE_URL` if using a different PostgreSQL instance with pgvector.

From the repository root, build the index.

```bash
.venv/bin/python -m scripts.week-03.retrieval ingest
```

Run a search scoped to one project. Set `W03_ALLOWED_PROJECTS` in the trusted
operator environment. The requested project must be within that scope.

```bash
W03_ALLOWED_PROJECTS=ALPHA .venv/bin/python -m scripts.week-03.retrieval search \
  --project ALPHA --question "What is the UAT sign-off date for Project Alpha?"
```

Run the 20 public evaluation queries with the training operator's project scope.

```bash
W03_ALLOWED_PROJECTS=ALPHA,BETA,GAMMA \
  .venv/bin/python -m scripts.week-03.retrieval evaluate
```

The evaluation writes `evidence/week-03/retrieval-eval.json`. Use `--output`
to save a separate run. The CLI intentionally uses operator-provided scope.
An HTTP deployment would need to derive scope from authenticated identity.

The ingestion manifest contains 15 indexed documents. It points to a synthetic
PDF rendering of PM-05. Its original TXT remains available as a reference.
PDF page numbers are one-based. TXT and Markdown use page 1 and offsets into the
extracted text. Offsets are zero-based and end-exclusive.

The retriever starts at 600 tokens per chunk with a 100-token overlap. It
embeds new or changed text using `text-embedding-3-small`. Within the authorized
project, it uses exact cosine distance and returns up to five ranked chunks.
The project filter runs in SQL before ranking and limiting.

## Week 5 read-only Jira agent

Run these steps from the repository root. Week 5 uses its own [Jira issues](data/jira/issues.json) and [20 evaluation scenarios](data/evaluation/agent_cases.json). You can run it independently of the Week 3 index and Week 4 API.

### 1. Install dependencies and run the tests

```bash
.venv/bin/python -m pip install -r requirements.txt -r scripts/week-05/requirements.txt
.venv/bin/python -m pytest -q tests/test_week05_agent.py tests/test_mock_jira.py
```

The tests cover the three read-only tools, project permissions, overdue and blocked issues, invalid input, Jira errors, and timeouts.

### 2. Start the Jira mock and the agent

In terminal 1, start the mock and leave it running.

```bash
.venv/bin/python -m uvicorn app.mock_jira:app --port 8001
```

In terminal 2, choose one command. Both use port 8003 and give the agent permission to read project BETA.

**Simulated mode** uses a local parser and requires no API key.

```bash
W05_MODE=simulated W05_ALLOWED_PROJECT=BETA \
  .venv/bin/python -m uvicorn app.week05_agent:app --port 8003
```

**Live mode** sends the request to OpenAI for tool selection and reads issue data from the same Jira mock. Set `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env.local` before starting the server.

```bash
W05_MODE=live W05_ALLOWED_PROJECT=BETA \
  .venv/bin/python -m uvicorn app.week05_agent:app --env-file .env.local --port 8003
```

### 3. Demo an allowed request and a denied request

In terminal 3, send this request in either mode.

```bash
curl -sS http://127.0.0.1:8003/analyze -H 'Content-Type: application/json' \
  -d '{"request":"Use get_sprint_issues on Project BETA with {\"project_key\":\"BETA\",\"sprint_id\":12}"}' \
  | .venv/bin/python -m json.tool
```

Look for `authorization: "allow"`, `called: true`, and `status: "ok"`. Inspect `answer.blocked` for BETA-103 and its blocker. Repeat the request with **both** occurrences of BETA in the payload changed to ALPHA. Keep the server scope set to BETA. The expected trace shows `authorization: "deny"`, `status: "blocked"`, and `called: false`.

For a browser demo, open [Swagger UI](http://127.0.0.1:8003/docs), select **POST /analyze → Try it out**, enter the JSON body, and click **Execute**. In live mode, you can also try `{"request":"Which issues are blocked in sprint 12 of project BETA?"}`.

### 4. Evaluate all 20 cases and inspect the workbook

The evaluator starts the Jira mock in-process. You can stop both demo servers with Ctrl+C before running it.

```bash
.venv/bin/python -m scripts.week-05.evaluate
```

Open the generated [Week 5 workbook](evidence/week-05/evidence.xlsx). The script reopens it after export to check the three sheets, the 20 unique scenario IDs, and the scores.

| Sheet | What to check |
|---|---|
| Comparison| Compare AGENT-02 and AGENT-05. Both ask for BETA sprint 12. Their session permissions differ. |
| Trace | AGENT-02 returns 10 issue keys. AGENT-05 is denied before Jira is called. |
| Scores| Check tool accuracy against the 85% threshold and unauthorized calls blocked against 100%. Review argument accuracy, per-tool F1, errors, and timeouts separately. |

The default workbook measures simulated selection. To evaluate the live model on the same cases and save a separate workbook, use the evaluator's `--live` and `--output` flags.

```bash
.venv/bin/python -m scripts.week-05.evaluate --live --output evidence/week-05/live.xlsx
```

Each Week 5 API response includes request-level `usage.input_tokens`, `usage.output_tokens`, and `usage.total_tokens`. The Trace sheet records the same counts per scenario. Simulated requests use zero model tokens. If a live request has no provider usage report, the API returns null counts and Excel shows N/A. A denied Jira request can still use tokens during tool selection.

To follow an individual request, watch the agent's Uvicorn terminal at the default INFO level. Match the response's `request_id` to the log lines for tool selection, argument validation, authorization, the Jira GET, and the final status. A denied request ends before the Jira GET. On exceptions the terminal also shows the failing step, exception class, and traceback locations. Prompts, headers, and raw exception messages are omitted.

## Week 6 — weekly reports and PM approval

Run from the repository root with Python 3.11+ in Bash. The local training API uses a
server-configured PM credential for ALPHA. Keep it on loopback. No model key or Docker
is needed. The shared Week 3 tokenizer may download its vocabulary on first import.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pytest -q tests/test_week06.py
export W06_PM=$(openssl rand -hex 24)
.venv/bin/python -m uvicorn app.week06:create_app --factory --port 8060 &
server=$!
# Wait for "Application startup complete" in this shell.
.venv/bin/python -m scripts.week-06.demo
.venv/bin/python -m scripts.week-06.demo --approve
.venv/bin/python -m scripts.week-06.evaluate
.venv/bin/python -m scripts.week-06.evaluate --output /tmp/week06.xlsx
kill "$server"
```

The evaluator runs in-process and works with the server stopped. Each execution adds
fresh reports to the local ignored SQLite file and replaces the selected workbook.
See the [walkthrough](step-by-step-week-06.md) and [submission](evidence/week-06/submission.md).

## Week 7 — secured MVP and AWS staging

Slide 34 requires a repeatable staging release, latency, model usage and cost,
tool traces, authorization, input validation and adversarial regression tests.
Slide 35 suggests technologies. The two Lambdas, private RDS, Terraform, OIDC,
Excel and the NAT-free design are additional delivery requirements.

HTTP API → FastAPI/Mangum application Lambda → synchronous private data Lambda
→ PostgreSQL 16 with pgvector. Only the first function contacts SSM, OpenAI and
the Lambda API. Both use one image pinned by digest. The private function
generates an IAM DB token locally, validates the regional RDS CA and reuses a
connection. There is no public database, NAT, gateway to the VPC or DB password
in the application. The Jira fixture runs in-process, including on Lambda.

### Run locally

Use Python 3.13, Docker with Compose v2 and a clean synthetic database. Run
from the repository root. Keep the same exported values in the terminal used
for the client. Do not overwrite existing dotenv files.

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export W07_MEMBER=$(openssl rand -hex 32) W07_PM=$(openssl rand -hex 32)
docker compose up --build
```

For a second terminal, use a shared private, ignored .env with those two
values or start Compose detached with `docker compose up --build -d` in the
first terminal. The app runs idempotent schema setup at startup. Jira on
127.0.0.1:8001 is an independent teaching mock without production auth.

```bash
export W07_DSN=postgresql://training:training@127.0.0.1:5432/aibootcamp
.venv/bin/python -m pytest -q
.venv/bin/python -m scripts.week-07.demo
.venv/bin/python -m scripts.week-07.evaluate
W07_URL=http://127.0.0.1:8000 .venv/bin/python -m scripts.week-07.evaluate --output /tmp/w07.xlsx
```

Without W07_URL, the runner uses FastAPI TestClient, a direct adapter and
W07_DSN. It creates temporary bearer values if missing. With W07_URL, supply
the deployed member and PM tokens. Each run upserts synthetic documents and
creates two test reports. Use an authorized isolated environment. The output
is [evidence.xlsx](evidence/week-07/evidence.xlsx). Empty usage and cost
cells mean unavailable. The HTTP runner exits nonzero on failed cases.
Repository scan, pytest, Terraform and container checks are separate CI gates.

For a standalone server after starting just the db service, run
`.venv/bin/python -c 'from app.w07.data import migrate; migrate()'`, then
`.venv/bin/python -m uvicorn app.w07.api:app --no-access-log`.
Set W07_KEY and W07_MODEL together for live OpenAI requests and re-run ingest.
With no key, local feature hashing and exact line extraction support offline
regression. The live-only /meeting endpoint uses Week 2 structured output.
No real Jira mutation or mail is sent. Delivery means a committed inbox row.

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS -X POST -H "Authorization: Bearer $W07_PM" http://127.0.0.1:8000/ingest
curl -fsS -H "Authorization: Bearer $W07_MEMBER" -H 'Content-Type: application/json' -d '{"project":"ALPHA","question":"UAT sign-off date"}' http://127.0.0.1:8000/ask
```

Only /health is public. ALPHA members can read, ask and analyze. The PM can
also ingest, generate, review and send. Optional W07_OTHER maps to a BETA PM.
F01 uses Week 3 chunks and Week 4 grounded citations. F02 uses Week 5 Jira
validation and blocker rules. F03 invokes the Week 6 report builder. F04
locks immutable versioned reports for PM review, audit and idempotent delivery.
To import trusted historical fixtures locally, run
`.venv/bin/python -m scripts.week-07.import_sqlite .week06.sqlite`.
Matching report IDs are skipped. Import into an empty target first and compare
the counts. No SQLite file is included in the deployment.

### GitHub Actions CI

**Verified on 31 December 2026.** [Run 52917892372](https://github.com/hminhquan/hminhquan-ai-engineering-learning/actions/runs/52917892372)
passed for [commit f9731a4](https://github.com/hminhquan/hminhquan-ai-engineering-learning/commit/f9731a421a1e92a24edbb9b178c5022992deef8f).
Pytest passed all 74 tests with two warnings. The HTTP evaluation passed
16/16 functional checks and 10/10 security cases. Both Lambda container
smoke tests passed. **Automated CD is disabled.** The first staging deployment
used local Terraform and the image built by this CI run.

[Week 7 CI](.github/workflows/ci.yml) runs on pull requests and pushes to
`week-07/LLMops-security-staging`. It has no manual dispatch trigger. Three
jobs run in parallel on Ubuntu. A failure in any job blocks release.

| Job | Checks in execution order | Evidence |
| --- | --- | --- |
| `tests` | Python 3.13 and PostgreSQL 16 with pgvector, Ruff lint and format, HTTP evaluation, workbook upload, full pytest suite, pip-audit | `sanitized/evidence.xlsx` and job logs |
| `infrastructure` | Terraform 1.11.4 format, backend-disabled initialization and validation of both roots, Trivy configuration scan, Gitleaks with full checkout history | Terraform and scanner logs |
| `image` | Build one Linux AMD64 Lambda image, scan with Trivy, invoke both handlers using the [smoke script](scripts/week-07/smoke.sh) | On push, `tested-image/image.tar` retained for two days |

Trivy blocks **CRITICAL** findings. Review lower severities separately.
The test job attempts the workbook upload, pytest and pip-audit even after
an earlier step fails. An uploaded workbook alone does not prove CI passed.

```mermaid
flowchart LR
  Event[PR or Week 7 push] --> Tests[Tests and evaluation]
  Event --> Infra[Terraform and scans]
  Event --> Image[Build, scan and smoke]
  Tests --> Gate{All three passed?}
  Infra --> Gate
  Image --> Gate
  Gate -->|No| Stop[Release blocked]
  Gate -->|Yes| Eligible{Week 7 push and CD enabled?}
  Eligible -->|No| Done[CI only]
  Eligible -->|Yes| Review[Staging approval]
  Review --> OIDC[OIDC and ECR] --> Apply[Terraform] --> Verify[Migration, smoke and traces]
```

#### Inspect a run and download Excel evidence

1. Open [Actions → Week 7 CI](https://github.com/hminhquan/hminhquan-ai-engineering-learning/actions/workflows/ci.yml).
   Select the run for the intended branch and verify its commit SHA and event.
2. Expand each job. In `tests`, inspect the evaluation output for SEC-01
   through SEC-10 and the pytest summary for regressions.
3. On the run summary, download **Artifacts → sanitized**, extract the ZIP
   and open `evidence.xlsx`. Check **Tổng quan**, then filter **Security**
   and **Functional** by status. The workbook is generated before CI finishes,
   so use the run conclusion for pipeline status.
4. For a release, confirm the same successful push run also produced
   **tested-image**. Never substitute an image from a PR or a different SHA.

With an authenticated GitHub CLI, run these commands from the repository root.
The example selects the recorded run. Replace the ID for a newer run.

```bash
gh run list --branch week-07/LLMops-security-staging --limit 10
RUN=52917892372
gh run view "$RUN" --json headSha,event,conclusion,url
gh run view "$RUN" --log-failed
gh run download "$RUN" -n sanitized -D "evidence/week-07/run-$RUN"
```

For an active run, use `gh run watch "$RUN" --exit-status`. If an artifact has
expired, rerun CI for the reviewed commit and inspect the new run.

#### Reproduce CI checks locally

Complete the Python and Compose setup above. Use an isolated local database.
The following Bash commands clear the remote target and live model settings
inside a subshell. They leave the staging environment unchanged.

```bash
(
  set -e
  unset W07_URL W07_KEY W07_MODEL PARAM DATA_FUNCTION DB_HOST
  export W07_DSN=postgresql://training:training@127.0.0.1:5432/aibootcamp
  docker compose up -d --wait db
  .venv/bin/python -m pip install ruff==0.17.8 pip-audit
  .venv/bin/ruff check app/w07 scripts/week-07 tests/test_week07.py
  .venv/bin/ruff format --check app/w07 scripts/week-07 tests/test_week07.py
  .venv/bin/python -m scripts.week-07.evaluate --output /tmp/week07-ci.xlsx
  .venv/bin/python -m pytest -q
  .venv/bin/pip-audit -r requirements.txt
)
```

Use Terraform, Gitleaks, Trivy, Docker, curl and jq for the remaining checks.
A temporary Terraform data directory keeps these checks separate from any
initialized staging backend. No AWS credentials or apply are required.

```bash
(
  set -e
  terraform fmt -check -recursive infra/terraform
  for root in infra/terraform/{bootstrap,staging}; do
    export TF_DATA_DIR="$(mktemp -d)"
    terraform -chdir="$root" init -backend=false -lockfile=readonly
    terraform -chdir="$root" validate
  done
  trivy config --severity CRITICAL --exit-code 1 infra
  gitleaks git --redact=100
  docker build --platform linux/amd64 --provenance=false -t w07 .
  trivy image --severity CRITICAL --exit-code 1 w07
  bash scripts/week-07/smoke.sh
)
```

### CD and AWS staging

The [reusable staging workflow](.github/workflows/deploy-staging.yml) runs
only for a successful push to the Week 7 branch in the original repository
when the repository variable `STAGING_ENABLED` equals `true`. Pull requests
cannot deploy. The current setting is `false`. Keep credentials on the
operator's machine and in AWS. GitHub staging has no deployment secrets.

| Release control | Behavior when configured |
| --- | --- |
| Environment | The `staging` environment restricts deployment branches and requires independent approval before OIDC and planning. Self-approval is blocked. |
| Configuration | `STAGING_ROLE` and `STATE_BUCKET` identify the OIDC role and S3 backend. The current workflow also expects `DB_MASTER` and `RUNTIME_JSON`. Keep CD off until an approved credential strategy is in place. |
| Image | Download the same run's tested image, assume the AWS role via OIDC, publish the commit SHA tag to ECR, compare image IDs and resolve the immutable digest. |
| Terraform | Lock the encrypted S3 state and reject plans containing creates, deletes or updates outside Lambda functions. Initial provisioning and infrastructure changes require separate administrator review. |
| Verification | Run [release.py](scripts/week-07/release.py) to migrate, ingest synthetic fixtures, test the API and find the same readiness trace in both Lambda log groups. |

The original CI commit predates the network tags and Lambda permissions
boundaries used during provisioning. Reconcile those Terraform changes with
the deployment branch before any automated release. See the
[Terraform runbook](infra/terraform/README.md) for bootstrap, rollback and cleanup.

#### Verify staging and trace a request

The Singapore deployment passed 16 functional checks and 10 safety cases
on 31 December 2026 using the mock model and private RDS PostgreSQL 16.16.
[Health](https://7286qfycg3.execute-api.ap-southeast-1.amazonaws.com/health)
is public. An anonymous readiness request should return 401.

```bash
W07_URL=https://7286qfycg3.execute-api.ap-southeast-1.amazonaws.com
curl -fsS "$W07_URL/health"
curl -sS -o /dev/null -w '%{http_code}\n' "$W07_URL/ready"
```

For an authorized demo on the original deployment machine, the following
command reads the local tokens without displaying them. It upserts fixtures,
creates two synthetic reports and records one mock delivery.

```bash
(
  set +x
  set -e
  export W07_URL=https://7286qfycg3.execute-api.ap-southeast-1.amazonaws.com
  runtime="$HOME/.config/ai-mvp-staging/runtime.json"
  W07_MEMBER=$(jq -er .member "$runtime")
  W07_PM=$(jq -er .pm "$runtime")
  export W07_MEMBER W07_PM
  .venv/bin/python -m scripts.week-07.evaluate --output /tmp/week07-staging.xlsx
)
```

Copy the trace ID for `ready` from the terminal or **Telemetry** sheet.
In [CloudWatch Logs Insights](https://ap-southeast-1.console.aws.amazon.com/cloudwatch/home?region=ap-southeast-1#logsV2:logs-insights),
select `/aws/lambda/ai-mvp-application-staging` and
`/aws/lambda/ai-mvp-data-access-staging`. Set the time range to include the
run and replace the placeholder below. Logs are retained for seven days.

```text
fields @timestamp, function, feature, tool, status, latency_ms
| filter trace_id = "REPLACE_WITH_TRACE_ID"
| sort @timestamp asc
```

Expect an application HTTP event and a data `health_check` event. Requests
denied before database access can appear only in the application group.

#### Troubleshooting

| Symptom | What to check |
| --- | --- |
| Database tests skip or fail | Check `W07_DSN`, database health and the vector extension. Clear `W07_URL` before local evaluation. |
| Security case passes with HTTP 403, 409 or 504 | Compare expected behavior and side effects. SEC-06 requires 409 and zero deliveries. SEC-08 expects a controlled timeout. |
| CI is green and staging is skipped | Check the event, branch and `STAGING_ENABLED`. This is the expected result while CD is disabled. |
| Release waits for approval or fails configuration checks | Verify the independent reviewer, environment variables and approved credential setup. Never print secret values. |
| Terraform rejects a release plan | Review the infrastructure changes separately. Preserve the state lock and plan guard. |
| Smoke tests fail after apply | Inspect both log groups, then follow the [rollback procedure](infra/terraform/README.md#4-rollback-and-cleanup) with a retained compatible digest. |

See the [Vietnamese demo guide](step-by-step-week-07.md),
[security report](evidence/week-07/security-report.md) and
[cost assumptions](evidence/week-07/aws-cost-estimation.md).
