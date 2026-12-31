# Weekly Submission – W07 / hminhquan

**Feature (F01–F04 or Foundation)** · Integrated hardening of F01 project Q&A,
F02 sprint health, F03 report drafting and F04 permissions and review.

**What I studied** · [OWASP GenAI Top 10](https://genai.owasp.org/llm-top-10/),
[Microsoft GenAIOps](https://learn.microsoft.com/en-us/training/paths/operationalize-gen-ai-apps/)
and private data access with IAM DB authentication.

**What I built** · FastAPI and private RPC handlers, pgvector, transactional
report migration, tracing, Docker, Terraform and gated GitHub workflows.
Slides 34–35 define the hardening and release goals. The serverless topology,
Excel, import utility and cost comparison are additional deliverables.

**How to run** · Follow the [README](../../README.md#week-7--secured-mvp-and-aws-staging)
and [Vietnamese guide](../../step-by-step-week-07.md). Use an isolated database.

**Results** · Local Python 3.13 with PGlite and pgvector via the PostgreSQL
socket on 127.0.0.1:55432. Tests use deterministic embeddings, in-process
Jira, real SQL and FastAPI HTTP TestClient. No live OpenAI call. See
[workbook](evidence.xlsx) and [security report](security-report.md).

| Check | Observed result |
|---|---|
| Baseline | 59 passed, 1 failed before source edits |
| Full regression with W07_DSN | 73 passed, 1 failed, 2 warnings |
| W07 | 14 pytest cases passed, including 16 HTTP functional and 10 official safety scenarios |
| SQLite import repeated twice | 44 matching reports, 283 matching events and 10 inbox entries after both runs |
| Terraform 1.11.4 / AWS 6.75.0 | fmt, offline init and validate passed for both roots. No plan or apply |
| Static checks | Ruff on Week 7 and actionlint passed. Trivy IaC 0 critical, 1 high. pip-audit clean after pypdf upgrade |
| Docker / AWS | Compose config passed. Build blocked by unavailable Docker daemon. AWS CLI absent. Handler calls tested in Python only |
| CI configured / CI verified | Yes / no |
| Staging deployed / verified | No / no |

### Slide 34 acceptance

| Expected | Verification | Actual | Evidence | Status | Remaining action |
|---|---|---|---|---|---|
| Reproduce deployment from docs and pipeline | Clean deployment and second release | Config validated only | [Runbook](../../infra/terraform/README.md) | BLOCKED | Resolve gates, approve and deploy |
| No critical findings or leaked credentials | All-ref Gitleaks, dependency, IaC and image scans | One historical OpenAI key pattern on separate local branch. Image scan outstanding | [Findings](security-report.md) | FAIL | Confirm revocation, investigate history and rescan |
| No sensitive logs | Synthetic canary and both log groups | Local tests passed, cloud logs unavailable | [Tests](../../tests/test_week07.py) | NOT VERIFIED | Inspect deployed traces |
| Functional and safety suites green in CI | Successful trusted push run | Local Week 5 failure, no CI run | [CI](../../.github/workflows/ci.yml) | BLOCKED | Resolve reference date rule and rerun CI |

**Known failures / trade-offs** · Week 5 test_sprint expects BETA-104 excluded.
The fixture says To Do and due 2026-12-02. The code checks unfinished issues
before 2026-12-17. No gold labels, fixtures or expected results changed.
PGlite does not demonstrate RDS IAM, real concurrent clients or recovery.
CI approval precedes plan. Initial provisioning needs an administrator.

**Demo link** · Local command `.venv/bin/python -m scripts.week-07.demo`. No hosted URL.

**PR link** · None. No commit, push or PR authorized.

**Next action** · Confirm key revocation and Week 5 semantics with the owner,
run Docker and CI, obtain staging approval and review a live trace with the AI Lead.
