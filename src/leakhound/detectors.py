"""The eight leak detectors. Each one is read-only and returns Findings."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from . import pricing
from .models import Finding, ignored, owner_of, tags_to_dict

LEAKHOUND_CREATED = "leakhound:created"


@dataclass
class ScanConfig:
    """Thresholds. Every value can be set through environment variables in the Lambda."""

    min_age_days: int = 1  # grace period for brand-new resources
    snapshot_max_age_days: int = 90
    stopped_max_days: int = 7
    idle_window_days: int = 7
    idle_cpu_percent: float = 5.0
    nat_idle_gb: float = 1.0
    lb_idle_requests: int = 0
    now: datetime = field(default_factory=lambda: datetime.now(UTC))  # clock used for ages
    metrics_now: datetime = field(default_factory=lambda: datetime.now(UTC))  # clock for CloudWatch windows


def _age_days(when: datetime, now: datetime) -> float:
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return (now - when).total_seconds() / 86400


def _metric_sum(cw, namespace, metric, dims, cfg: ScanConfig, stat="Sum"):
    """Returns (value, datapoints) over the idle window, or (None, 0) when there is no data."""
    end = cfg.metrics_now
    start = end - timedelta(days=cfg.idle_window_days)
    resp = cw.get_metric_statistics(
        Namespace=namespace,
        MetricName=metric,
        Dimensions=dims,
        StartTime=start,
        EndTime=end,
        Period=86400,
        Statistics=[stat],
    )
    points = resp.get("Datapoints", [])
    if not points:
        return None, 0
    values = [p[stat] for p in points]
    if stat == "Average":
        return sum(values) / len(values), len(points)
    return sum(values), len(points)


# 1 ─ Unattached EBS volumes ──────────────────────────────────────────────────
def unattached_volumes(ec2, region: str, cfg: ScanConfig) -> list[Finding]:
    out = []
    for page in ec2.get_paginator("describe_volumes").paginate(Filters=[{"Name": "status", "Values": ["available"]}]):
        for v in page["Volumes"]:
            tags = tags_to_dict(v.get("Tags"))
            if ignored(tags) or _age_days(v["CreateTime"], cfg.now) < cfg.min_age_days:
                continue
            cost = pricing.ebs_month(v["VolumeType"], v["Size"])
            out.append(
                Finding(
                    kind="unattached_ebs",
                    region=region,
                    resource_id=v["VolumeId"],
                    title=f"Unattached {v['VolumeType']} volume ({v['Size']} GiB)",
                    detail=f"Not attached to any instance for {int(_age_days(v['CreateTime'], cfg.now))} days.",
                    monthly_cost=cost,
                    est_monthly_saving=cost,
                    action="snapshot_and_delete_volume",
                    owner=owner_of(tags),
                    tags=tags,
                )
            )
    return out


# 2 ─ Elastic IPs not attached to anything ────────────────────────────────────
def idle_elastic_ips(ec2, region: str, cfg: ScanConfig) -> list[Finding]:
    out = []
    for a in ec2.describe_addresses().get("Addresses", []):
        if a.get("AssociationId") or a.get("InstanceId") or a.get("NetworkInterfaceId"):
            continue
        tags = tags_to_dict(a.get("Tags"))
        if ignored(tags):
            continue
        out.append(
            Finding(
                kind="idle_eip",
                region=region,
                resource_id=a.get("AllocationId", a.get("PublicIp")),
                title=f"Unused Elastic IP {a.get('PublicIp')}",
                detail="Public IPv4 address is allocated but not associated with anything.",
                monthly_cost=pricing.PUBLIC_IPV4_MONTH,
                est_monthly_saving=pricing.PUBLIC_IPV4_MONTH,
                action="release_address",
                owner=owner_of(tags),
                tags=tags,
            )
        )
    return out


# 3 ─ Old snapshots that no AMI uses ──────────────────────────────────────────
def old_snapshots(ec2, region: str, cfg: ScanConfig) -> list[Finding]:
    used = set()
    for img in ec2.describe_images(Owners=["self"]).get("Images", []):
        for bdm in img.get("BlockDeviceMappings", []):
            snap = bdm.get("Ebs", {}).get("SnapshotId")
            if snap:
                used.add(snap)
    out = []
    for page in ec2.get_paginator("describe_snapshots").paginate(OwnerIds=["self"]):
        for s in page["Snapshots"]:
            tags = tags_to_dict(s.get("Tags"))
            age = _age_days(s["StartTime"], cfg.now)
            if s["SnapshotId"] in used or ignored(tags) or LEAKHOUND_CREATED in tags or age < cfg.snapshot_max_age_days:
                continue
            cost = round(pricing.SNAPSHOT_GB_MONTH * s["VolumeSize"], 2)
            out.append(
                Finding(
                    kind="old_snapshot",
                    region=region,
                    resource_id=s["SnapshotId"],
                    title=f"Snapshot older than {cfg.snapshot_max_age_days} days ({s['VolumeSize']} GiB)",
                    detail=f"{int(age)} days old and not used by any AMI.",
                    monthly_cost=cost,
                    est_monthly_saving=cost,
                    action="delete_snapshot",
                    owner=owner_of(tags),
                    tags=tags,
                )
            )
    return out


# 4 ─ gp2 volumes that should be gp3 ──────────────────────────────────────────
def gp2_volumes(ec2, region: str, cfg: ScanConfig) -> list[Finding]:
    out = []
    flt = [{"Name": "volume-type", "Values": ["gp2"]}, {"Name": "status", "Values": ["in-use"]}]
    for page in ec2.get_paginator("describe_volumes").paginate(Filters=flt):
        for v in page["Volumes"]:
            tags = tags_to_dict(v.get("Tags"))
            if ignored(tags):
                continue
            cost = pricing.ebs_month("gp2", v["Size"])
            saving = round(cost - pricing.ebs_month("gp3", v["Size"]), 2)
            out.append(
                Finding(
                    kind="gp2_to_gp3",
                    region=region,
                    resource_id=v["VolumeId"],
                    title=f"gp2 volume can move to gp3 ({v['Size']} GiB)",
                    detail="gp3 is about 20% cheaper with the same or better baseline speed. The change is online, no downtime.",
                    monthly_cost=cost,
                    est_monthly_saving=saving,
                    action="migrate_to_gp3",
                    owner=owner_of(tags),
                    tags=tags,
                )
            )
    return out


# 5 ─ Instances stopped for a long time (still paying for disks) ──────────────
_STOP_TIME = re.compile(r"\((\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")


def stopped_instances(ec2, region: str, cfg: ScanConfig) -> list[Finding]:
    out = []
    flt = [{"Name": "instance-state-name", "Values": ["stopped"]}]
    for page in ec2.get_paginator("describe_instances").paginate(Filters=flt):
        for r in page["Reservations"]:
            for i in r["Instances"]:
                tags = tags_to_dict(i.get("Tags"))
                if ignored(tags):
                    continue
                m = _STOP_TIME.search(i.get("StateTransitionReason", ""))
                stopped_at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC) if m else i["LaunchTime"]
                days = _age_days(stopped_at, cfg.now)
                if days < cfg.stopped_max_days:
                    continue
                vol_ids = [b["Ebs"]["VolumeId"] for b in i.get("BlockDeviceMappings", []) if "Ebs" in b]
                cost = 0.0
                if vol_ids:
                    for v in ec2.describe_volumes(VolumeIds=vol_ids)["Volumes"]:
                        cost += pricing.ebs_month(v["VolumeType"], v["Size"])
                cost = round(cost, 2)
                out.append(
                    Finding(
                        kind="stopped_instance",
                        region=region,
                        resource_id=i["InstanceId"],
                        title=f"Instance stopped for {int(days)} days ({i['InstanceType']})",
                        detail=f"Still paying for {len(vol_ids)} attached volume(s). Snapshot and terminate if it is no longer needed.",
                        monthly_cost=cost,
                        est_monthly_saving=cost,
                        action=None,
                        owner=owner_of(tags),
                        tags=tags,
                    )
                )
    return out


# 6 ─ NAT gateways that move almost no traffic ────────────────────────────────
def idle_nat_gateways(ec2, cw, region: str, cfg: ScanConfig) -> list[Finding]:
    out = []
    for page in ec2.get_paginator("describe_nat_gateways").paginate(Filters=[{"Name": "state", "Values": ["available"]}]):
        for n in page["NatGateways"]:
            tags = tags_to_dict(n.get("Tags"))
            if ignored(tags) or _age_days(n["CreateTime"], cfg.now) < cfg.min_age_days:
                continue
            sent, _ = _metric_sum(cw, "AWS/NATGateway", "BytesOutToDestination", [{"Name": "NatGatewayId", "Value": n["NatGatewayId"]}], cfg)
            gb = (sent or 0) / 1e9
            if gb >= cfg.nat_idle_gb:
                continue
            out.append(
                Finding(
                    kind="idle_nat_gateway",
                    region=region,
                    resource_id=n["NatGatewayId"],
                    title="NAT gateway with almost no traffic",
                    detail=f"Sent {gb:.2f} GB in the last {cfg.idle_window_days} days. The hourly charge alone is about ${pricing.NAT_GATEWAY_MONTH}/month.",
                    monthly_cost=pricing.NAT_GATEWAY_MONTH,
                    est_monthly_saving=pricing.NAT_GATEWAY_MONTH,
                    action=None,
                    owner=owner_of(tags),
                    tags=tags,
                )
            )
    return out


# 7 ─ Load balancers with no targets or no requests ───────────────────────────
def idle_load_balancers(elbv2, cw, region: str, cfg: ScanConfig) -> list[Finding]:
    out = []
    for page in elbv2.get_paginator("describe_load_balancers").paginate():
        for lb in page["LoadBalancers"]:
            arn = lb["LoadBalancerArn"]
            tag_desc = elbv2.describe_tags(ResourceArns=[arn])["TagDescriptions"]
            tags = tags_to_dict(tag_desc[0]["Tags"]) if tag_desc else {}
            if ignored(tags) or _age_days(lb["CreatedTime"], cfg.now) < cfg.min_age_days:
                continue
            targets = 0
            try:
                groups = elbv2.describe_target_groups(LoadBalancerArn=arn).get("TargetGroups", [])
            except elbv2.exceptions.TargetGroupNotFoundException:
                groups = []
            for tg in groups:
                targets += len(elbv2.describe_target_health(TargetGroupArn=tg["TargetGroupArn"])["TargetHealthDescriptions"])
            reason = None
            if targets == 0:
                reason = "has no registered targets"
            elif lb.get("Type") == "application":
                dim = "/".join(arn.split(":loadbalancer/")[-1].split("/"))
                reqs, points = _metric_sum(cw, "AWS/ApplicationELB", "RequestCount", [{"Name": "LoadBalancer", "Value": dim}], cfg)
                if points and (reqs or 0) <= cfg.lb_idle_requests:
                    reason = f"served {int(reqs or 0)} requests in {cfg.idle_window_days} days"
            if not reason:
                continue
            out.append(
                Finding(
                    kind="idle_load_balancer",
                    region=region,
                    resource_id=lb["LoadBalancerName"],
                    title=f"Idle {lb.get('Type', 'load')} balancer",
                    detail=f"The load balancer {reason}.",
                    monthly_cost=pricing.LOAD_BALANCER_MONTH,
                    est_monthly_saving=pricing.LOAD_BALANCER_MONTH,
                    action=None,
                    owner=owner_of(tags),
                    tags=tags,
                )
            )
    return out


# 8 ─ Running instances that do almost nothing ────────────────────────────────
def idle_instances(ec2, cw, region: str, cfg: ScanConfig) -> list[Finding]:
    out = []
    flt = [{"Name": "instance-state-name", "Values": ["running"]}]
    for page in ec2.get_paginator("describe_instances").paginate(Filters=flt):
        for r in page["Reservations"]:
            for i in r["Instances"]:
                tags = tags_to_dict(i.get("Tags"))
                if ignored(tags):
                    continue
                avg, points = _metric_sum(cw, "AWS/EC2", "CPUUtilization", [{"Name": "InstanceId", "Value": i["InstanceId"]}], cfg, stat="Average")
                if avg is None or points < 3 or avg >= cfg.idle_cpu_percent:
                    continue
                cost = pricing.ec2_month(i["InstanceType"])
                out.append(
                    Finding(
                        kind="idle_instance",
                        region=region,
                        resource_id=i["InstanceId"],
                        title=f"Idle {i['InstanceType']} instance (avg CPU {avg:.1f}%)",
                        detail=f"Average CPU {avg:.1f}% over {points} days. Downsizing one size saves about half; stopping saves it all.",
                        monthly_cost=cost,
                        est_monthly_saving=round(cost * 0.5, 2),
                        action=None,
                        owner=owner_of(tags),
                        tags=tags,
                    )
                )
    return out


DETECTORS = [
    "unattached_ebs",
    "idle_eip",
    "old_snapshot",
    "gp2_to_gp3",
    "stopped_instance",
    "idle_nat_gateway",
    "idle_load_balancer",
    "idle_instance",
]
