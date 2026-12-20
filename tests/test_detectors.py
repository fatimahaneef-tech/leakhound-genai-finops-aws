from conftest import REGIONS

from leakhound import scanner
from leakhound.detectors import ScanConfig


def by_kind(findings):
    out = {}
    for f in findings:
        out.setdefault(f.kind, []).append(f)
    return out


def test_finds_every_planted_leak(seeded, later):
    findings, errors = scanner.scan(list(REGIONS), later, seeded)
    assert errors == []
    k = by_kind(findings)
    assert len(k["unattached_ebs"]) == 3  # 500 gp2, 200 io1, 1000 st1 (the ignore-tagged one is skipped)
    assert len(k["idle_eip"]) == 3  # the associated EIP is not flagged
    assert len(k["idle_nat_gateway"]) == 2  # the busy NAT (8 GB/day) is not flagged
    assert len(k["idle_load_balancer"]) == 1  # only the ALB with no targets
    assert {f.resource_id for f in k["idle_load_balancer"]} == {"campaign-2025-alb"}
    assert len(k["idle_instance"]) == 2  # m5.xlarge at 2% and g5.xlarge at 0.8%; web at 55% is busy
    assert len(k["stopped_instance"]) == 1
    assert any(f.est_monthly_saving == 20.48 for f in k["gp2_to_gp3"])  # the 1 TiB data disk


def test_protected_and_in_use_resources_are_never_flagged(seeded, later):
    findings, _ = scanner.scan(list(REGIONS), later, seeded)
    ec2 = seeded.client("ec2", region_name="us-east-1")
    protected = ec2.describe_volumes(Filters=[{"Name": "tag:Name", "Values": ["legal-hold"]}])["Volumes"][0]["VolumeId"]
    ami_snaps = {b["Ebs"]["SnapshotId"] for i in ec2.describe_images(Owners=["self"])["Images"] for b in i["BlockDeviceMappings"]}
    flagged = {f.resource_id for f in findings}
    assert protected not in flagged
    assert not (ami_snaps & flagged)


def test_grace_period_skips_new_resources(seeded):
    findings, _ = scanner.scan(list(REGIONS), ScanConfig(), seeded)  # real clock: everything is minutes old
    kinds = {f.kind for f in findings}
    assert "unattached_ebs" not in kinds and "old_snapshot" not in kinds and "stopped_instance" not in kinds


def test_totals_and_sorting(seeded, later):
    findings, _ = scanner.scan(list(REGIONS), later, seeded)
    t = scanner.totals(findings)
    assert findings[0].kind == "idle_instance" and findings[0].region == "eu-west-1"  # the idle GPU tops the list
    assert t["monthly_saving"] == round(sum(f.est_monthly_saving for f in findings), 2)
    assert t["yearly_saving"] == round(t["monthly_saving"] * 12, 2)
    assert list(t["by_kind"])[0] == "idle_instance"


def test_owner_tag_is_reported(seeded, later):
    findings, _ = scanner.scan(list(REGIONS), later, seeded)
    gpu = next(f for f in findings if f.kind == "idle_instance" and f.region == "eu-west-1")
    assert gpu.owner == "ml-team"
