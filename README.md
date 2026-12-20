<p align="center">
  <img src="docs/assets/banner.png" alt="LeakHound: finds, explains and safely fixes AWS cost leaks" width="100%">
</p>

<p align="center">
  <img alt="AWS" src="https://img.shields.io/badge/AWS-Lambda%20%C2%B7%20EventBridge%20%C2%B7%20Bedrock-FF9900?logo=amazonwebservices&logoColor=white">
  <img alt="Terraform" src="https://img.shields.io/badge/IaC-Terraform-7B42BC?logo=terraform&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-19%20passing-1F9D55">
  <img alt="FinOps" src="https://img.shields.io/badge/FinOps-cost%20guard-F2542D">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-blue">
</p>

<p align="center"><b>Every weekday morning, LeakHound scans your AWS account for wasted money, tells you in plain English what it found, and fixes the safe ones after a single approval click.</b></p>

---

## The problem

Companies waste about **29% of their cloud spend**. That's Flexera's 2026 State of the Cloud figure, and it is the first time in five years the number has gone *up*: AI workloads and new pricing models make costs harder to see. FinOps has moved into engineering too: 78% of FinOps teams now report to the CTO or CIO (State of FinOps 2026).

Most of that waste is boring and repeatable:

- a 500 GiB disk left behind when a server was deleted,
- a NAT gateway in a test VPC that nobody uses, at ~$33 a month,
- a GPU instance from an AI experiment still running at 1% CPU,
- nightly snapshots that were never given a retention period.

Nothing alerts on these, so they sit on the bill for months. **LeakHound is a small, safe, serverless robot that hunts them down every day.**

## What it does

<p align="center"><img src="docs/assets/demo-terminal.png" alt="make demo output: $798.27 per month of waste found, 22 leaks, 16 one-click fixes, a spend spike from Amazon Bedrock, and a safe fix applied through the approval endpoint" width="92%"></p>

1. **Finds** leaks with 8 detectors in every region you choose.
2. **Prices** each one in dollars per month, so you fix the biggest first.
3. **Spots spend spikes** in Cost Explorer data (robust z-score), and names the service that caused them.
4. **Explains** the findings in plain English with **Amazon Bedrock**. If Bedrock is off or fails, a built-in summary takes over.
5. **Reports** by email (SNS) and Slack, with a polished HTML report stored in S3.
6. **Fixes** the safe ones after a person clicks a **signed, expiring approval link**. A disk is backed up to a snapshot before it is deleted, and it runs in dry-run mode until you turn it off.

<p align="center"><img src="docs/assets/report-top.png" alt="HTML report: $798.27 per month waste found, spend spike alert, AI summary and a bar chart of where the money leaks" width="92%"></p>

## The 8 detectors

| # | Leak | How it is found | Fix |
|---|---|---|---|
| 1 | Unattached EBS volumes | `status = available`, older than the grace period | One click: **snapshot backup, then delete** |
| 2 | Unused Elastic IPs | not associated with anything ($3.65/month each) | One click: **release** |
| 3 | Old snapshots | older than 90 days and not used by any AMI | One click: **delete** |
| 4 | gp2 volumes | in use, but gp3 is ~20% cheaper | One click: **move to gp3** (online, no downtime) |
| 5 | Long-stopped instances | stopped for 7+ days, still paying for disks | Report to owner |
| 6 | Idle NAT gateways | under 1 GB sent in 7 days (CloudWatch) | Report to owner |
| 7 | Idle load balancers | no registered targets, or zero requests in 7 days | Report to owner |
| 8 | Idle instances (GPU too) | average CPU under 5% for 7 days | Report to owner |

Risky changes (stopping servers, deleting network pieces) are **never automatic**: LeakHound tells the owner (from the `owner` tag) and leaves the decision to a person.

---

## Architecture

<p align="center"><img src="docs/diagrams/architecture.png" alt="Architecture: EventBridge Scheduler triggers the Scanner Lambda, which reads EBS, EC2, NAT gateways, load balancers, CloudWatch and Cost Explorer, then writes to Bedrock, DynamoDB, S3 and SNS. The engineer clicks a signed link to API Gateway, which calls the Approver Lambda to back up and fix." width="100%"></p>

> Editable version: [`docs/diagrams/leakhound.drawio`](docs/diagrams/leakhound.drawio) (open at [app.diagrams.net](https://app.diagrams.net)). The PNGs are drawn from code by [`docs/diagrams/generate.py`](docs/diagrams/generate.py).

| Piece | AWS service | Why |
|---|---|---|
| Trigger | EventBridge Scheduler | Weekdays 07:00, timezone-aware, retries twice |
| Brain | Lambda (Python 3.12, arm64) | Runs the 8 detectors across regions in under a minute; Graviton is cheaper |
| AI summary | Amazon Bedrock (Converse API) | Turns numbers into a short note a manager reads; strict "don't invent numbers" prompt |
| Spend spikes | Cost Explorer | Daily spend by service; one $0.01 call per run |
| Memory | DynamoDB (on demand, TTL 90 days, PITR) | Finding history and fix status |
| Reports | S3 (private, encrypted, TLS only, 90-day lifecycle) | HTML + JSON, shared by a 7-day presigned link |
| Alerts | SNS email + optional Slack | Daily summary; also receives Lambda error alarms and AWS Budget alerts |
| Approvals | API Gateway (HTTP API) + Approver Lambda | GET shows a confirm page, POST applies the fix |
| Secrets | SSM Parameter Store (SecureString) | HMAC key for approval links, Slack webhook |
| Watching itself | CloudWatch alarms + X-Ray tracing | Any Lambda error pages you |

### How a one-click fix stays safe

```mermaid
sequenceDiagram
    autonumber
    participant S as Scanner Lambda
    participant E as Engineer
    participant A as API Gateway
    participant F as Approver Lambda
    participant AWS as EC2 / EBS
    S->>E: Report with signed link (HMAC-SHA256, expires in 72 h)
    E->>A: GET /approve (opens confirm page, changes nothing)
    E->>A: POST /approve ("Yes, fix it")
    A->>F: verify signature + expiry
    F->>AWS: re-check live state and leakhound:ignore tag
    F->>AWS: create snapshot backup and wait for it
    F->>AWS: delete volume / release IP / move to gp3
    F->>E: Done page, status saved in DynamoDB
```

Five layers of safety: **dry run by default** · **signed, expiring links** (a forged link gets HTTP 403) · **two clicks** (GET never changes anything) · **live re-check** before acting · **backup before delete**. On top of that, the Approver's IAM policy refuses to touch anything tagged `leakhound:ignore=true`, even if the code had a bug.

## Pipeline

<p align="center"><img src="docs/diagrams/pipeline.png" alt="Pipeline: git push runs ruff, pytest with 19 tests on simulated AWS, the end-to-end demo, Terraform fmt validate tflint and Checkov. The manual deploy workflow uses GitHub OIDC, terraform plan, approval, apply and a smoke test." width="100%"></p>

- **`ci.yaml`** (every pull request): ruff lint and format · 19 pytest tests on a simulated AWS account · the full demo, uploaded as a build artifact · `terraform fmt`, `validate`, `tflint` · Checkov security scan.
- **`deploy.yaml`** (manual, protected `aws` environment): GitHub OIDC to AWS (no stored keys) · `terraform plan` · `apply` when chosen · a smoke test that runs one scan.

---

## Try it in 1 minute (no AWS account, no cost)

The demo runs the real code against a simulated AWS account ([moto](https://github.com/getmoto/moto)). It plants 22 leaks next to healthy resources that must not be flagged, then scans, summarizes, approves one fix end to end, and scans again.

```bash
git clone https://github.com/fatimahaneef-tech/leakhound-genai-finops-aws
cd leakhound-aws-finops
python3 -m venv .venv && source .venv/bin/activate
make install          # pip install -r requirements-dev.txt
make demo             # writes demo/output/report.html
make test             # 19 tests
```

Open `demo/output/report.html` in your browser to see the full report (a copy is in [`docs/sample-report.html`](docs/sample-report.html)).

## Deploy to your AWS account (about 10 minutes)

**You need:** an AWS account with admin rights for the first deploy, the AWS CLI logged in (`aws sts get-caller-identity` works), Terraform 1.6 or newer, and an S3 bucket for Terraform state.

**1. (Optional) Turn on the AI summary.** In the Amazon Bedrock console, open **Model access** and enable a small, cheap model (for example a Claude Haiku model). Copy its model ID or inference profile ID. Skip this step and LeakHound uses its built-in summary.

**2. Configure.**

```bash
cd infra/terraform
cp envs/dev.tfvars.example envs/dev.tfvars          # set alert_email, scan_regions, bedrock_model_id
cp envs/backend.hcl.example envs/backend.hcl        # set your state bucket
```

**3. Deploy.**

```bash
cd ../..
make tf-init
make tf-plan
make deploy            # creates about 35 resources
```

**4. Confirm the email.** AWS sends a "Subscription Confirmation" email to `alert_email`. Click the link, or no reports arrive.

**5. Run a scan now** (instead of waiting for the schedule):

```bash
make run-now           # prints run_id, totals and the report link
```

You get the email within a minute. Open the report link, look at the findings, and click a fix button. While `dry_run = true` it only shows what *would* happen.

**6. Go live.** When you trust the findings, set `dry_run = false` in `envs/dev.tfvars` and run `make deploy` again.

**7. Remove everything:** `make destroy`.

### Deploy from GitHub Actions instead

Create an IAM role that trusts GitHub's OIDC provider for this repo. Then add these **repository variables**: `AWS_DEPLOY_ROLE_ARN`, `AWS_REGION`, `TF_STATE_BUCKET`, `ALERT_EMAIL`, and optionally `BEDROCK_MODEL_ID`. Finally run **Actions → deploy → plan / apply**.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `alert_email` | (required) | Who gets the daily report |
| `scan_regions` | `us-east-1, us-west-2, eu-west-1` | Regions to scan |
| `schedule` | `cron(0 7 ? * MON-FRI *)` | When to scan (`schedule_timezone`, default UTC) |
| `dry_run` | `true` | Approved fixes are only simulated |
| `bedrock_model_id` | `""` | AI summary model; empty means the built-in summary |
| `enable_cost_explorer` | `true` | Daily spend spike check ($0.01 per run) |
| `slack_webhook_url` | `""` | Also post to Slack (stored encrypted) |
| `monthly_budget_usd` | `0` | Adds an AWS Budget (80% forecast, 100% actual alerts) |
| `thresholds` | see `variables.tf` | Grace period, snapshot age, idle CPU %, NAT GB, and more |

Skip any resource forever by tagging it `leakhound:ignore = true`. Findings show the `owner` (or `team`) tag, so the right person gets asked.

## What it costs to run

An estimate for one account, 3 regions, weekdays:

| Item | Monthly |
|---|---|
| Lambda (about 22 runs × ~60 s × 512 MB, arm64) | about $0 (inside the free tier) |
| Cost Explorer API (1 call per run) | about $0.22 |
| Bedrock summary (about 3k tokens per run, small model) | a few cents |
| DynamoDB, S3, SNS email, API Gateway, SSM, logs | cents |
| **Total** | **about $1 per month** |

One deleted 500 GiB gp2 disk ($50/month) pays for about 4 years of LeakHound.

## Verified

| Check | Result |
|---|---|
| `pytest` (detectors, fixes, approval links, handlers, anomaly, report, Bedrock fallback) | **19 passed** |
| End-to-end demo on a simulated 2-region account | 22 leaks found, **$798.27/month**; protected, in-use and busy resources correctly skipped |
| Approval flow | confirm page 200 → fix 200; forged link **403**; dry-run changes nothing |
| `ruff check` + `ruff format --check` | clean |
| `actionlint` on both workflows | clean |
| `terraform fmt` | clean (`validate`, `tflint` and Checkov run in CI) |

> Prices are us-east-1 on-demand list prices, used to rank and estimate (`src/leakhound/pricing.py`, override with `PRICE_OVERRIDES`). Your bill may differ by region and discounts.

## Repository layout

```text
leakhound/
├── src/leakhound/
│   ├── detectors.py      # the 8 read-only detectors
│   ├── scanner.py        # runs them across regions, totals
│   ├── anomaly.py        # Cost Explorer spend spike detection
│   ├── summarizer.py     # Amazon Bedrock summary + safe fallback
│   ├── remediate.py      # the 4 safe fixes (backup first, live re-check)
│   ├── approval.py       # signed, expiring approval links
│   ├── report.py         # HTML + JSON report
│   ├── store.py          # DynamoDB history
│   ├── notify.py         # SNS + Slack
│   ├── handlers.py       # Lambda entry points
│   └── pricing.py        # price estimates
├── tests/                # 19 tests, AWS simulated with moto
├── demo/                 # seed a messy account + run everything locally
├── infra/terraform/      # Lambda, Scheduler, API GW, DynamoDB, S3, SNS, SSM, IAM, alarms, budget
├── .github/workflows/    # ci.yaml, deploy.yaml (OIDC)
└── docs/                 # diagrams (.png + .drawio), screenshots
```

## Roadmap

- [ ] Multi-account scanning through AWS Organizations (assume a read-only role per account)
- [ ] Detectors for idle RDS, unused SageMaker endpoints and over-provisioned Lambda memory
- [ ] Weekly trend report: waste found vs. waste fixed (money saved so far)
- [ ] FOCUS-format export for FinOps tools
- [ ] Azure and GCP detectors behind the same report

---

<p align="center"><sub>Built with AWS Lambda, EventBridge Scheduler, Amazon Bedrock, Cost Explorer, DynamoDB, S3, SNS, API Gateway, Terraform and GitHub Actions · MIT licensed</sub></p>
