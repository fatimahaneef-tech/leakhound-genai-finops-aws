"""LeakHound demo: no AWS account, no cost. Runs the real code against a simulated AWS account (moto).

python demo/run_demo.py            → writes demo/output/report.html and findings.json
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "src"), str(HERE)]

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
(HERE / "no-default-amis.json").write_text("[]")
os.environ["MOTO_AMIS_PATH"] = str(HERE / "no-default-amis.json")  # an empty account, like a real one
for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
    os.environ[k] = "testing"

import boto3  # noqa: E402
import seed  # noqa: E402
from moto import mock_aws  # noqa: E402

from leakhound import approval, handlers, report  # noqa: E402
from leakhound.detectors import ScanConfig  # noqa: E402

OUT = HERE / "output"
B, R, D, G, Y, X = "\033[1m", "\033[31m", "\033[2m", "\033[32m", "\033[33m", "\033[0m"


def line(text=""):
    print(text, flush=True)


def main():
    OUT.mkdir(exist_ok=True)
    regions = ("us-east-1", "eu-west-1")
    with mock_aws():
        session = boto3.session.Session(region_name="us-east-1")
        line(f"{B}🐾 LeakHound demo{X} {D}(simulated AWS account, nothing real is touched){X}")
        line(f"{D}1/4 Seeding a messy account in {', '.join(regions)} ...{X}")
        seed.seed(session, regions)

        # Supporting resources the Lambda expects (created by Terraform in real life).
        session.client("ssm").put_parameter(Name="/leakhound/approval-secret", Type="SecureString", Value="demo-secret")
        session.client("dynamodb").create_table(
            TableName="leakhound-findings",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "finding_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "finding_id", "AttributeType": "S"}],
        )
        session.client("s3").create_bucket(Bucket="leakhound-reports-demo")
        topic = session.client("sns").create_topic(Name="leakhound-alerts")["TopicArn"]
        os.environ.update(
            {
                "REGIONS": ",".join(regions),
                "FINDINGS_TABLE": "leakhound-findings",
                "REPORTS_BUCKET": "leakhound-reports-demo",
                "TOPIC_ARN": topic,
                "APPROVAL_SECRET_PARAM": "/leakhound/approval-secret",
                "API_URL": "https://demo.execute-api.us-east-1.amazonaws.com",
                "DRY_RUN": "false",
                "ENABLE_COST_EXPLORER": "false",
            }
        )

        # Simulate the account 120 days later so ages (snapshots, stopped servers) mean something.
        cfg = ScanConfig(min_age_days=1, now=datetime.now(UTC) + timedelta(days=120))
        series, by_service = seed.cost_history()
        line(f"{D}2/4 Running 8 detectors + spend anomaly check ...{X}")
        result = handlers.run_scan(session, cfg, cost_series=series, cost_by_service=by_service)

        t = result["totals"]
        line()
        line(f"{B}{R}  ${t['monthly_saving']:,.2f}/month of waste found{X}  {D}(${t['yearly_saving']:,.0f}/year){X}")
        line(f"  {t['findings']} leaks · {t['auto_fixable']} one-click fixes · {len(result['errors'])} errors")
        line()
        for f in result["findings"][:10]:
            line(f"  {Y}{f['severity'].upper():<6}{X} ${f['est_monthly_saving']:>8,.2f}  {f['title']:<52} {D}{f['region']}{X}")
        if len(result["findings"]) > 10:
            line(f"  {D}... and {len(result['findings']) - 10} more{X}")
        if result["anomaly"]:
            a = result["anomaly"]
            line(f"\n  {R}Spend spike{X} {a['date']}: ${a['spend']:,.0f} vs normal ${a['baseline']:,.0f} (driver: {a['driver']})")
        line(f"\n{B}Summary ({result['summary_source']}){X}\n{result['summary']}\n")

        # Approve the biggest safe fix end to end through the real approval Lambda.
        line(f"{D}3/4 Approving the biggest safe fix through the approval endpoint ...{X}")
        fix = next((f for f in result["findings"] if f.get("action") == "snapshot_and_delete_volume"), None) or next(f for f in result["findings"] if f.get("action"))
        url = approval.make_link(os.environ["API_URL"], "demo-secret", fix["finding_id"])
        q = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))
        get = handlers.approve_handler({"requestContext": {"http": {"method": "GET"}}, "queryStringParameters": q}, None, session)
        post = handlers.approve_handler({"requestContext": {"http": {"method": "POST"}}, "body": f"f={q['f']}&exp={q['exp']}&sig={q['sig']}"}, None, session)
        status = post["body"].split("<h1>")[1].split("</h1>")[0]
        line(f"  confirm page: HTTP {get['statusCode']} → fix: HTTP {post['statusCode']} {G}{status}{X} · {fix['title']}")
        bad = handlers.approve_handler({"requestContext": {"http": {"method": "POST"}}, "body": f"f={q['f']}&exp={q['exp']}&sig=forged"}, None, session)
        line(f"  forged link:  HTTP {bad['statusCode']} {G}rejected{X}")

        line(f"{D}4/4 Re-scanning after the fix ...{X}")
        after = handlers.run_scan(session, cfg, cost_series=series, cost_by_service=by_service)
        line(f"  waste now ${after['totals']['monthly_saving']:,.2f}/month ({G}-${t['monthly_saving'] - after['totals']['monthly_saving']:,.2f}{X})")

        links = {f["finding_id"]: approval.make_link(os.environ["API_URL"], "demo-secret", f["finding_id"]) for f in result["findings"] if f.get("action")}
        (OUT / "report.html").write_text(report.render_html(result, links))
        (OUT / "findings.json").write_text(report.render_json(result))
        sns_msgs = len(boto3.client("s3").list_objects_v2(Bucket="leakhound-reports-demo").get("Contents", []))
        line(f"\n{G}✔{X} Report: demo/output/report.html\n{G}✔{X} JSON:   demo/output/findings.json\n{D}  ({sns_msgs} report files written to S3 in the simulator){X}")


if __name__ == "__main__":
    main()
