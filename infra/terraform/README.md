# Singapore staging runbook

**Authorization required.** The commands below that write AWS resources,
publish an image or change IAM require explicit approval. Use an isolated
account and temporary SSO credentials. Confirm account, budget, service quotas
and a clean CI run. The first Singapore staging deployment was verified on
31 December 2026 using local Terraform and the image from
[CI run 52917892372](https://github.com/hminhquan/hminhquan-ai-engineering-learning/actions/runs/52917892372).
For the existing environment, inspect the current state before reusing any
bootstrap commands. See [CI and staging verification](../../README.md#github-actions-ci).

Use Terraform 1.11.4, AWS CLI v2, GitHub CLI, jq, Python 3.13 and Docker.
Keep TF_LOG and shell tracing disabled. Work from the repository root.

## 1. Administrator bootstrap

```bash
export AWS_REGION=ap-southeast-1 AWS_DEFAULT_REGION=ap-southeast-1
aws sts get-caller-identity
aws rds describe-orderable-db-instance-options --engine postgres --db-instance-class db.t4g.small --query 'OrderableDBInstanceOptions[?starts_with(EngineVersion, `16.`) && SupportsIAMDatabaseAuthentication].EngineVersion'
terraform fmt -check -recursive infra/terraform
B=infra/terraform/bootstrap
S=infra/terraform/staging
terraform -chdir="$B" init
terraform -chdir="$B" validate
read -rp 'Approved IAM boundary ARN: ' TF_VAR_boundary_arn
export TF_VAR_boundary_arn
terraform -chdir="$B" plan
terraform -chdir="$B" apply
bucket=$(terraform -chdir="$B" output -raw bucket)
repo=$(terraform -chdir="$B" output -raw repository)
```

Stop if the RDS query returns no matching minor. Check available concurrency
with `aws lambda get-account-settings --query AccountLimit`. Singapore currently
has ten shared executions. Leave reserve_concurrency false for this account.
The API stage limits bursts to five and the database login allows four sessions.
Under load a request can still be throttled or receive HTTP 503. If at least
107 unreserved executions become available, enable reserve_concurrency in
both initial and subsequent plans to allocate three app and four data slots.
Check pgvector support for the specific minor. Import an existing GitHub
OIDC provider into bootstrap state before applying if the account already
has one. Check the repository subject before use. Keep bootstrap state
encrypted on a restricted administrator machine, backed up separately.
Only staging uses the new private, encrypted, versioned S3 backend. The
release role reads and writes one state key and deletes only its lock.
The approved boundary must allow the scoped actions in oidc.tf.

## 2. First image and foundation

Use only an approved green **push** run for the Week 7 branch. Verify its
head SHA, source repository and the artifact in the GitHub UI. Do not publish
PR artifacts. Use a new temporary directory and a previously unused tag.

```bash
read -rp 'Approved CI run ID: ' RUN
sha=$(gh run view "$RUN" --json headSha --jq .headSha)
test "$(gh run view "$RUN" --json conclusion --jq .conclusion)" = success || exit 1
test "$(git rev-parse HEAD)" = "$sha" || exit 1
tmp=$(mktemp -d)
gh run download "$RUN" -n tested-image -D "$tmp"
docker load -i "$tmp/image.tar"
aws ecr get-login-password | docker login --username AWS --password-stdin "${repo%/*}"
docker tag w07 "$repo:$sha"
docker push "$repo:$sha"
export TF_VAR_digest=$(aws ecr describe-images --repository-name ai-mvp-staging --image-ids imageTag="$sha" --query 'imageDetails[0].imageDigest' --output text)
terraform -chdir="$S" init -backend-config="bucket=$bucket" -backend-config=key=staging.tfstate -backend-config=region=ap-southeast-1 -backend-config=use_lockfile=true -backend-config=encrypt=true
terraform -chdir="$S" validate
read -rsp 'Master password: ' TF_VAR_master
read -rsp 'Runtime JSON: ' TF_VAR_settings
export TF_VAR_master TF_VAR_settings
terraform -chdir="$S" plan
terraform -chdir="$S" apply
export W07_URL=$(terraform -chdir="$S" output -raw url)
DB_MASTER="$TF_VAR_master" RUNTIME_JSON="$TF_VAR_settings" .venv/bin/python -m scripts.week-07.release
unset TF_VAR_master TF_VAR_settings
```

Store a high-entropy RDS-compatible master value in the approved environment
secret store. Supply runtime JSON with unique random strings for member and
pm, optionally other, key and model. Omit key for deterministic demos.
Optional rates maps each live model to input and output USD per million
tokens. Only set it after checking the [official price](https://openai.com/api/pricing/)
and recording the effective date. No default rates or simulated usage.
Both Terraform inputs are ephemeral and use write-only AWS attributes.
Increment revision deliberately to rotate both values and align the GitHub
secrets. Never pass secrets on the command line or upload state or plans.

The release helper sends the master value just in a synchronous, signed TLS
Invoke payload to the private function. The migration opens a verified TLS
session as bootstrap, creates vector, tables and the mvp login, grants rds_iam
and table privileges, then closes it. No function environment stores the
master. Do not enable invocation payload capture, debug logging or event
destinations. Ordinary requests use SigV4 DB tokens signed locally. There
is no SSM call inside the VPC. Optional, separately approved historical
import uses DB_MASTER and `python -m scripts.week-07.import_sqlite .week06.sqlite --staging`
before running the demo. Only use trusted synthetic inputs under 5.5 MB.
The import generates correlation IDs for historical events without traces.

## 3. Subsequent GitHub releases

**Current status** — Keep repository variable `STAGING_ENABLED=false`.
Credentials remain local and in AWS. The GitHub staging environment has
no deployment secrets. The initial deployment used network tags and Lambda
permissions boundaries missing from commit f9731a4.
Reconcile the deployment branch with the live configuration before release.

The [CI workflow](../../.github/workflows/ci.yml) can call the reusable
[release workflow](../../.github/workflows/deploy-staging.yml) after all
three jobs succeed on a trusted Week 7 push. It requires the repository
flag to be true, independent environment approval, variables `STATE_BUCKET`
and `STAGING_ROLE`, and secrets `DB_MASTER` and `RUNTIME_JSON`. The current
secret handling decision keeps this path disabled. Protect workflow changes,
prevent self-review and restrict deployments to `week-07/LLMops-security-staging`.
Do not configure AWS access keys. Keep a separate admin identity for foundation
changes. The CD role can publish and update existing function code but cannot
provision the VPC, database or IAM roles. Review inherited IAM grants to exclude
other data invokers. The environment approval occurs **before** OIDC and plan.
The JSON plan guard rejects changes outside Lambda updates. No plan artifact
crosses jobs. Recheck provider read permissions and the boundary on first run.

The release uses the passing run's saved image, compares the local and ECR
image IDs, applies its digest once via Terraform, migrates, seeds, exercises
the HTTP suite and waits for one trace in both log groups. Review the job
summary and URL. Failure after apply requires explicit rollback.

## 4. Rollback and cleanup

Find a retained, compatible digest with `aws ecr describe-images --repository-name ai-mvp-staging`.
Set TF_VAR_digest to that digest, supply the same ephemeral inputs and backend,
review a fresh staging plan and approve apply. Re-run smoke tests. Avoid
destructive schema changes during application rollback. Restore a snapshot
to a separate instance only after explicit approval. ECR keeps ten images.
Protect the known good release from expiring before a rollback.

To retire staging, get separate approval, export evidence, confirm a unique
final snapshot name, change deletion_protection to false in a reviewed admin
apply, then review `terraform -chdir="$S" plan -destroy`. Only after approval
run `terraform -chdir="$S" destroy`. Wait for ENIs to detach. Inspect retained
snapshots, logs, ECR images, bucket versions and billable storage. Preserve
bootstrap and the state bucket until all dependent environments are gone.
Never delete a shared OIDC provider or circumvent prevent_destroy.

The gateway writes only request ID, route template, status and latency to
/aws/apigateway/ai-mvp-staging. Check regional API Gateway log delivery
permissions on first provisioning. Join request_id to the application's
HTTP record before querying both Lambda groups by trace_id.
