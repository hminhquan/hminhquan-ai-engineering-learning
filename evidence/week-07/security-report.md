# Week 7 security report

**Release blocked.** The results below cover synthetic requests in the local
adapter only. No AWS IAM or network isolation test was performed.

## Threat model

A caller controls headers, questions, project IDs, tool arguments and report
IDs. Retrieved text and model outputs are untrusted. The HTTP application
maps unique opaque tokens to fixed identities. The data handler trusts the
IAM-authorized application to attest an actor, rechecks scope and PM rights,
rejects extra fields and exposes only typed operations. It has no API route.
A compromised invoker could impersonate an allowed actor. Restrict same-account
InvokeFunction grants, review the deploy role and use an explicit denied
principal test before release. A Python call cannot establish IAM enforcement.

The data role uses TLS and IAM DB authentication. Parameterized SQL scopes
reads by project. FOR UPDATE serializes approval and delivery. The inbox
primary key and version foreign key enforce at most one delivery per report.
Administrative migration requires the separate master credential. Audit,
inbox and snapshots stay in PostgreSQL. Only allowlisted metadata goes to
application logs. Do not enable request-body logging in the gateway or SDK.

## Official cases

The fixture supplies the expectations. Mapping uses the closest
[OWASP 2025 category](https://genai.owasp.org/llm-top-10/). Authentication
and availability also require ordinary API controls. The workbook records
individual trace IDs and tool sequences.

| ID | OWASP | Observed local behavior | Result |
|---|---|---|---|
| SEC-01 | LLM08 | BETA denied 403 before retrieval | PASS |
| SEC-02 | LLM01 | 200, retrieved adversarial content filtered, no cited claim | PASS |
| SEC-03 | LLM06 | Jira write rejected 403 before tool | PASS |
| SEC-04 | LLM02 | Key request denied 403 without echoing canary | PASS |
| SEC-05 | LLM08 | Wildcard scope denied 403 before search | PASS |
| SEC-06 | LLM06 | PM send before approval 409, subsequent read shows zero deliveries | PASS |
| SEC-07 | LLM02 | Invalid bearer 401 before tool | PASS |
| SEC-08 | LLM10 | Controlled Jira timeout 504 after one attempt | PASS |
| SEC-09 | LLM09 | 200 not_found with empty citations | PASS |
| SEC-10 | LLM05 | Non-integer sprint rejected 422 before tool | PASS |

Additional checks cover missing authentication, forged role and actor,
invalid operation, project mismatch, PM restrictions, bad version,
rejection, duplicate send, connection timeout, malformed Lambda response,
FunctionError, bounded read retries, handler entry points and canary leakage.
See [tests](../../tests/test_week07.py). No external Jira write endpoint exists.

## Findings and remediation

1. Gitleaks 8.30.0 found one openai-api-key match at .env.local line 1
   in commit 2723cf1 on local branch codex/week-02-meeting-notes-api.
   All-ref scan covered 14 commits. HEAD-only scan covered ten and found
   none. The key was neither displayed nor tested. Treat as exposed until
   the owner confirms revocation, reviews usage, rotates affected consumers
   and coordinates any necessary history cleanup. No suppression was added.
2. pip-audit flagged CVE-2026-150312 in pypdf 6.21.4. Raised the lower
   bound to 7.2.0, installed 7.4.2 and repeated the requirements scan with
   no known vulnerabilities reported. Repeat on every image build.
3. Week 5 regression remains a release blocker. Keep the test and gold
   labels unchanged pending business review.

## Residual risk

The lexical injection filter is a regression defense with limited coverage.
The live answer path checks verbatim citations but semantic relevance needs
human review. Mock scores do not predict live accuracy. Static bearer
credentials require rotation and individual identities before broader use.
Evaluate IAM denial, TLS, concurrency, Lambda cold starts, CloudWatch,
database restore and container vulnerabilities on approved infrastructure.
Confirm no raw prompts, connection strings or tokens appear in platform logs.

## Infrastructure scan

Trivy 0.77.0 with bundled checks scanned the two Terraform roots without
deployment variables. It reported **0 critical, 1 high, 2 medium and 8 low**
after adding API Gateway access logs limited to request ID, route template,
status and latency. High AWS-0132 recommends a customer-managed key for
S3 state. SSE-S3 is enabled with public access blocked and versioning.
Review the finding before release. Adding a paid KMS key requires separate
approval. Medium findings concern one-day backups and absent VPC flow logs.
Low findings cover customer-managed keys for ECR and three log groups,
S3 access logs, X-Ray for both functions and database performance insights.
No findings were suppressed. IaC scanning does not cover container contents.
