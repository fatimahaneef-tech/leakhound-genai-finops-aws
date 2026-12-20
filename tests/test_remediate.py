from conftest import REGIONS

from leakhound import remediate, scanner


def _finding(seeded, later, kind):
    findings, _ = scanner.scan(list(REGIONS), later, seeded)
    return next(f.to_dict() for f in findings if f.kind == kind)


def test_dry_run_changes_nothing(seeded, later):
    f = _finding(seeded, later, "unattached_ebs")
    out = remediate.execute(f, seeded, dry_run=True)
    assert out["status"] == "dry_run"
    ec2 = seeded.client("ec2", region_name=f["region"])
    assert ec2.describe_volumes(VolumeIds=[f["resource_id"]])["Volumes"]


def test_volume_is_backed_up_before_delete(seeded, later):
    f = _finding(seeded, later, "unattached_ebs")
    out = remediate.execute(f, seeded, dry_run=False)
    assert out["status"] == "fixed"
    ec2 = seeded.client("ec2", region_name=f["region"])
    snap = ec2.describe_snapshots(SnapshotIds=[out["backup"]])["Snapshots"][0]
    assert {t["Key"] for t in snap["Tags"]} >= {"leakhound:created", "leakhound:source-volume"}
    assert not ec2.describe_volumes(Filters=[{"Name": "volume-id", "Values": [f["resource_id"]]}])["Volumes"]


def test_ignore_tag_added_after_scan_is_respected(seeded, later):
    f = _finding(seeded, later, "unattached_ebs")
    ec2 = seeded.client("ec2", region_name=f["region"])
    ec2.create_tags(Resources=[f["resource_id"]], Tags=[{"Key": "leakhound:ignore", "Value": "true"}])
    assert remediate.execute(f, seeded, dry_run=False)["status"] == "skipped"


def test_release_ip_and_migrate_gp3(seeded, later):
    eip = _finding(seeded, later, "idle_eip")
    assert remediate.execute(eip, seeded, dry_run=False)["status"] == "fixed"
    gp2 = _finding(seeded, later, "gp2_to_gp3")
    assert remediate.execute(gp2, seeded, dry_run=False)["status"] == "fixed"
    ec2 = seeded.client("ec2", region_name=gp2["region"])
    assert ec2.describe_volumes(VolumeIds=[gp2["resource_id"]])["Volumes"][0]["VolumeType"] == "gp3"


def test_risky_findings_are_report_only(seeded, later):
    for kind in ("idle_instance", "idle_nat_gateway", "stopped_instance", "idle_load_balancer"):
        f = _finding(seeded, later, kind)
        assert remediate.execute(f, seeded, dry_run=False)["status"] == "skipped"
