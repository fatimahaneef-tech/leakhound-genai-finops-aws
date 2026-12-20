import json

from leakhound import approval, handlers


def _event(method, params):
    if method == "GET":
        return {"requestContext": {"http": {"method": "GET"}}, "queryStringParameters": params}
    return {"requestContext": {"http": {"method": "POST"}}, "body": "&".join(f"{k}={v}" for k, v in params.items())}


def test_full_run_stores_reports_and_alerts(seeded, later, infra):
    result = handlers.run_scan(seeded, later, cost_series=[], cost_by_service={})
    assert result["totals"]["findings"] > 10
    keys = [o["Key"] for o in seeded.client("s3").list_objects_v2(Bucket="reports")["Contents"]]
    assert any(k.endswith(".html") for k in keys) and any(k.endswith(".json") for k in keys)
    body = seeded.client("s3").get_object(Bucket="reports", Key=next(k for k in keys if k.endswith(".json")))["Body"].read()
    assert json.loads(body)["totals"] == result["totals"]
    items = seeded.resource("dynamodb").Table("findings").scan()["Items"]
    assert len(items) == result["totals"]["findings"] and {i["status"] for i in items} == {"open"}
    assert result["report_url"].startswith("https://")


def test_approval_flow_get_confirms_post_fixes(seeded, later, infra):
    result = handlers.run_scan(seeded, later, cost_series=[], cost_by_service={})
    fid = next(f["finding_id"] for f in result["findings"] if f["action"] == "release_address")
    q = dict(p.split("=") for p in approval.make_link("https://api", "s3cret", fid).split("?")[1].split("&"))
    page = handlers.approve_handler(_event("GET", q), None, seeded)
    assert page["statusCode"] == 200 and "Yes, fix it" in page["body"]
    done = handlers.approve_handler(_event("POST", q), None, seeded)
    assert done["statusCode"] == 200 and "Fixed" in done["body"]
    again = handlers.approve_handler(_event("GET", q), None, seeded)
    assert "Already fixed" in again["body"]


def test_forged_or_unknown_links_are_refused(seeded, later, infra):
    handlers.run_scan(seeded, later, cost_series=[], cost_by_service={})
    assert handlers.approve_handler(_event("POST", {"f": "x", "exp": "9999999999", "sig": "nope"}), None, seeded)["statusCode"] == 403
    q = dict(p.split("=") for p in approval.make_link("https://api", "s3cret", "does-not-exist").split("?")[1].split("&"))
    assert handlers.approve_handler(_event("GET", q), None, seeded)["statusCode"] == 404


def test_dry_run_mode_changes_nothing(seeded, later, infra, monkeypatch):
    monkeypatch.setenv("DRY_RUN", "true")
    result = handlers.run_scan(seeded, later, cost_series=[], cost_by_service={})
    f = next(f for f in result["findings"] if f["action"] == "snapshot_and_delete_volume")
    q = dict(p.split("=") for p in approval.make_link("https://api", "s3cret", f["finding_id"]).split("?")[1].split("&"))
    out = handlers.approve_handler(_event("POST", q), None, seeded)
    assert "Dry Run" in out["body"]
    ec2 = seeded.client("ec2", region_name=f["region"])
    assert ec2.describe_volumes(VolumeIds=[f["resource_id"]])["Volumes"]
