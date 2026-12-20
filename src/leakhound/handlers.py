"""AWS Lambda entry points.

scan_handler    – runs daily from EventBridge Scheduler: scan → summarize → store → report → alert
approve_handler – behind API Gateway: GET shows a confirm page, POST runs the approved fix
"""

from __future__ import annotations

import html
import json
import logging
import os
import uuid
from base64 import b64decode
from datetime import UTC, datetime
from urllib.parse import parse_qs

import boto3

from . import anomaly as anomaly_mod
from . import approval, remediate, report, scanner, store, summarizer
from .detectors import ScanConfig
from .notify import send_slack, send_sns

log = logging.getLogger()
log.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def _env_list(name: str, default: str) -> list[str]:
    return [r.strip() for r in os.environ.get(name, default).split(",") if r.strip()]


def _param(ssm, name: str) -> str:
    return ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"] if name else ""


def config_from_env() -> ScanConfig:
    return ScanConfig(
        min_age_days=int(os.environ.get("MIN_AGE_DAYS", 1)),
        snapshot_max_age_days=int(os.environ.get("SNAPSHOT_MAX_AGE_DAYS", 90)),
        stopped_max_days=int(os.environ.get("STOPPED_MAX_DAYS", 7)),
        idle_window_days=int(os.environ.get("IDLE_WINDOW_DAYS", 7)),
        idle_cpu_percent=float(os.environ.get("IDLE_CPU_PERCENT", 5)),
        nat_idle_gb=float(os.environ.get("NAT_IDLE_GB", 1)),
    )


def run_scan(session=None, cfg: ScanConfig | None = None, cost_series=None, cost_by_service=None) -> dict:
    """The whole pipeline. Used by the Lambda and by the local demo."""
    session = session or boto3.session.Session()
    regions = _env_list("REGIONS", session.region_name or "us-east-1")
    cfg = cfg or config_from_env()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]

    findings, errors = scanner.scan(regions, cfg, session)
    totals = scanner.totals(findings)

    # Spend anomaly (Cost Explorer). Optional: each call costs $0.01.
    spike = None
    try:
        if cost_series is None and os.environ.get("ENABLE_COST_EXPLORER", "true") == "true":
            cost_series, cost_by_service = anomaly_mod.fetch_daily_spend(session.client("ce", region_name="us-east-1"))
        if cost_series:
            spike = anomaly_mod.detect(cost_series)
            if spike:
                spike["driver"] = anomaly_mod.top_driver(cost_by_service or {})
    except Exception as exc:
        errors.append(f"cost-explorer: {exc.__class__.__name__}: {exc}")

    model_id = os.environ.get("BEDROCK_MODEL_ID", "")
    bedrock = session.client("bedrock-runtime", region_name=os.environ.get("BEDROCK_REGION", "us-east-1")) if model_id else None
    summary, source = summarizer.summarize(totals, findings, spike, model_id, bedrock)

    try:
        account = session.client("sts").get_caller_identity()["Account"]
    except Exception:
        account = "unknown"

    result = {
        "run_id": run_id,
        "account": account,
        "regions": regions,
        "totals": totals,
        "findings": [f.to_dict() for f in findings],
        "anomaly": spike,
        "summary": summary,
        "summary_source": source,
        "errors": errors,
    }

    # Approval links for the safe fixes.
    links = {}
    api_url, secret_param = os.environ.get("API_URL", ""), os.environ.get("APPROVAL_SECRET_PARAM", "")
    if api_url and secret_param:
        secret = _param(session.client("ssm"), secret_param)
        links = {f["finding_id"]: approval.make_link(api_url, secret, f["finding_id"]) for f in result["findings"] if f.get("action")}

    if os.environ.get("FINDINGS_TABLE"):
        table = session.resource("dynamodb").Table(os.environ["FINDINGS_TABLE"])
        store.save_findings(table, result["findings"], run_id)

    report_url = ""
    if os.environ.get("REPORTS_BUCKET"):
        s3 = session.client("s3")
        bucket = os.environ["REPORTS_BUCKET"]
        day = run_id[:8]
        key = f"reports/{day}/{run_id}.html"
        s3.put_object(Bucket=bucket, Key=key, Body=report.render_html(result, links).encode(), ContentType="text/html")
        s3.put_object(Bucket=bucket, Key=f"reports/{day}/{run_id}.json", Body=report.render_json(result).encode(), ContentType="application/json")
        report_url = s3.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=7 * 86400)
    result["report_url"] = report_url

    message = f"{summary}\n\nFull report (link valid 7 days):\n{report_url}" if report_url else summary
    if os.environ.get("TOPIC_ARN") and (findings or spike):
        subject = f"LeakHound: ${totals['monthly_saving']:,.0f}/month of cloud waste found"
        send_sns(session.client("sns"), os.environ["TOPIC_ARN"], subject, message)
    if os.environ.get("SLACK_WEBHOOK_PARAM") and (findings or spike):
        send_slack(_param(session.client("ssm"), os.environ["SLACK_WEBHOOK_PARAM"]), message)
    return result


def scan_handler(event, context):
    result = run_scan()
    log.info(json.dumps({"run_id": result["run_id"], "totals": result["totals"], "errors": result["errors"]}))
    return {"run_id": result["run_id"], "totals": result["totals"], "report_url": result["report_url"], "errors": result["errors"]}


# ── Approval endpoint ───────────────────────────────────────────────────────
PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LeakHound</title><style>body{{font-family:Inter,Arial,sans-serif;background:#F4F6FB;color:#121A33;display:grid;place-items:center;min-height:100vh;margin:0}}
.c{{background:#fff;border:1px solid #E3E8F2;border-radius:16px;padding:28px 32px;max-width:520px}}h1{{font-size:20px;margin:0 0 8px}}
p{{line-height:1.5}}button{{background:#F2542D;color:#fff;border:0;border-radius:10px;padding:12px 18px;font-weight:700;font-size:15px;cursor:pointer}}
.m{{color:#5B6785;font-size:13px}}</style></head><body><div class="c">{body}</div></body></html>"""


def _page(status: int, body: str) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}, "body": PAGE.format(body=body)}


def approve_handler(event, context, session=None):
    session = session or boto3.session.Session()
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    if method == "POST":
        raw = event.get("body") or ""
        if event.get("isBase64Encoded"):
            raw = b64decode(raw).decode()
        params = {k: v[0] for k, v in parse_qs(raw).items()}
    else:
        params = event.get("queryStringParameters") or {}
    fid, exp, sig = params.get("f", ""), params.get("exp", ""), params.get("sig", "")

    secret = _param(session.client("ssm"), os.environ["APPROVAL_SECRET_PARAM"])
    ok, why = approval.verify(secret, fid, exp, sig)
    if not ok:
        return _page(403, f"<h1>Link not valid</h1><p>{html.escape(why)}. Open the latest report for a fresh link.</p>")

    table = session.resource("dynamodb").Table(os.environ["FINDINGS_TABLE"])
    finding = store.get_finding(table, fid)
    if not finding:
        return _page(404, "<h1>Finding not found</h1><p>It may be older than 90 days.</p>")
    if finding.get("status") == "fixed":
        return _page(200, f"<h1>Already fixed</h1><p>{html.escape(finding.get('last_message', ''))}</p>")

    title = html.escape(finding["title"])
    saving = f"${float(finding['est_monthly_saving']):,.2f}/month"
    if method != "POST":
        form = (
            f"<form method='post'><input type='hidden' name='f' value='{html.escape(fid)}'>"
            f"<input type='hidden' name='exp' value='{html.escape(str(exp))}'><input type='hidden' name='sig' value='{html.escape(sig)}'>"
            f"<button type='submit'>Yes, fix it</button></form>"
        )
        return _page(
            200,
            f"<h1>{title}</h1><p><b>{html.escape(finding['resource_id'])}</b> in {html.escape(finding['region'])}"
            f"<br>Saves about <b>{saving}</b>.</p><p class='m'>{html.escape(finding['detail'])}</p>{form}",
        )

    dry_run = os.environ.get("DRY_RUN", "true") == "true"
    outcome = remediate.execute(finding, session, dry_run=dry_run)
    store.set_status(table, fid, outcome["status"], outcome["message"])
    log.info(json.dumps({"finding_id": fid, "outcome": outcome}))
    note = "<p class='m'>Dry-run mode is on, so nothing was changed. Set dry_run = false in Terraform to allow real fixes.</p>" if dry_run else ""
    return _page(200, f"<h1>{html.escape(outcome['status'].replace('_', ' ').title())}</h1><p>{html.escape(outcome['message'])}</p>{note}")
