"""Builds a realistic 'messy' AWS account inside the moto simulator.

Waste is planted on purpose, next to healthy resources that must NOT be flagged.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


def _tags(**kw):
    return [{"Key": k.replace("_", ":") if k == "leakhound_ignore" else k, "Value": v} for k, v in kw.items()]


def _cpu(cw, instance_id, value, days=7):
    now = datetime.now(UTC)
    cw.put_metric_data(
        Namespace="AWS/EC2",
        MetricData=[
            {"MetricName": "CPUUtilization", "Dimensions": [{"Name": "InstanceId", "Value": instance_id}], "Timestamp": now - timedelta(days=d, hours=1), "Value": value}
            for d in range(days)
        ],
    )


def _vpc(ec2, region):
    vpc = ec2.create_vpc(CidrBlock="10.0.0.0/16")["Vpc"]["VpcId"]
    subs = [ec2.create_subnet(VpcId=vpc, CidrBlock=f"10.0.{i}.0/24", AvailabilityZone=f"{region}{z}")["Subnet"]["SubnetId"] for i, z in enumerate("ab")]
    return vpc, subs


def _ami(ec2, region):
    """A golden image. Its snapshot is in use, so LeakHound must keep it."""
    vol = ec2.create_volume(Size=8, AvailabilityZone=f"{region}a")["VolumeId"]
    snap = ec2.create_snapshot(VolumeId=vol, Description="golden image root")["SnapshotId"]
    ec2.delete_volume(VolumeId=vol)
    return ec2.register_image(Name=f"golden-{region}", RootDeviceName="/dev/sda1", BlockDeviceMappings=[{"DeviceName": "/dev/sda1", "Ebs": {"SnapshotId": snap}}])[
        "ImageId"
    ]


AMIS: dict = {}


def _instance(ec2, itype, subnet, **tags):
    i = ec2.run_instances(
        ImageId=AMIS[ec2.meta.region_name],
        MinCount=1,
        MaxCount=1,
        InstanceType=itype,
        SubnetId=subnet,
        TagSpecifications=[{"ResourceType": "instance", "Tags": _tags(**tags)}],
    )["Instances"][0]
    return i["InstanceId"]


def seed(session, regions=("us-east-1", "eu-west-1")) -> dict:
    planted = {}
    # ── us-east-1: a busy production account with forgotten leftovers ─────────
    r = regions[0]
    ec2, cw, elb = (session.client(s, region_name=r) for s in ("ec2", "cloudwatch", "elbv2"))
    vpc, subs = _vpc(ec2, r)
    AMIS[r] = _ami(ec2, r)
    az = f"{r}a"

    # unattached disks (one is protected with the ignore tag)
    big = ec2.create_volume(
        Size=500, VolumeType="gp2", AvailabilityZone=az, TagSpecifications=[{"ResourceType": "volume", "Tags": _tags(Name="old-elastic-data", owner="data-team")}]
    )["VolumeId"]
    ec2.create_volume(
        Size=200,
        VolumeType="io1",
        Iops=3000,
        AvailabilityZone=az,
        TagSpecifications=[{"ResourceType": "volume", "Tags": _tags(Name="db-migration-temp", owner="platform")}],
    )
    ec2.create_volume(
        Size=100, VolumeType="gp3", AvailabilityZone=az, TagSpecifications=[{"ResourceType": "volume", "Tags": _tags(Name="legal-hold", leakhound_ignore="true")}]
    )

    # Elastic IPs: two forgotten, one in use
    for _ in range(2):
        ec2.allocate_address(Domain="vpc")
    web = _instance(ec2, "t3.medium", subs[0], Name="web-1", owner="web-team")
    used = ec2.allocate_address(Domain="vpc")["AllocationId"]
    ec2.associate_address(AllocationId=used, InstanceId=web)
    _cpu(cw, web, 55.0)

    # a busy server with a big gp2 data disk (gp2 → gp3 saving)
    data = ec2.create_volume(Size=1024, VolumeType="gp2", AvailabilityZone=az)["VolumeId"]
    ec2.attach_volume(VolumeId=data, InstanceId=web, Device="/dev/sdf")

    # an idle, oversized server
    idle = _instance(ec2, "m5.xlarge", subs[0], Name="reporting-batch", owner="analytics")
    _cpu(cw, idle, 2.1)

    # a server stopped months ago, still paying for its disk
    stopped = _instance(ec2, "r5.large", subs[1], Name="poc-ml-feature-store", owner="ml-team")
    extra = ec2.create_volume(Size=300, VolumeType="gp3", AvailabilityZone=f"{r}b")["VolumeId"]
    ec2.attach_volume(VolumeId=extra, InstanceId=stopped, Device="/dev/sdg")
    ec2.stop_instances(InstanceIds=[stopped])

    # old snapshots nobody needs (the golden image snapshot above must be kept)
    for v in (big, big, data):
        ec2.create_snapshot(VolumeId=v, Description="nightly backup, retention never set")

    # NAT gateways: one idle, one busy
    for i, busy in enumerate((False, True)):
        eip = ec2.allocate_address(Domain="vpc")["AllocationId"]
        nat = ec2.create_nat_gateway(SubnetId=subs[i], AllocationId=eip)["NatGateway"]["NatGatewayId"]
        if busy:
            now = datetime.now(UTC)
            cw.put_metric_data(
                Namespace="AWS/NATGateway",
                MetricData=[
                    {
                        "MetricName": "BytesOutToDestination",
                        "Dimensions": [{"Name": "NatGatewayId", "Value": nat}],
                        "Timestamp": now - timedelta(days=d, hours=1),
                        "Value": 8e9,
                    }
                    for d in range(7)
                ],
            )

    # load balancers: one with no targets, one serving traffic
    sg = ec2.create_security_group(GroupName="alb", Description="alb", VpcId=vpc)["GroupId"]
    elb.create_load_balancer(Name="campaign-2025-alb", Subnets=subs, SecurityGroups=[sg], Type="application", Tags=_tags(owner="marketing"))
    live = elb.create_load_balancer(Name="web-alb", Subnets=subs, SecurityGroups=[sg], Type="application")["LoadBalancers"][0]
    tg = elb.create_target_group(Name="web-tg", Protocol="HTTP", Port=80, VpcId=vpc, TargetType="instance")["TargetGroups"][0]
    elb.register_targets(TargetGroupArn=tg["TargetGroupArn"], Targets=[{"Id": web}])
    elb.create_listener(LoadBalancerArn=live["LoadBalancerArn"], Protocol="HTTP", Port=80, DefaultActions=[{"Type": "forward", "TargetGroupArn": tg["TargetGroupArn"]}])

    # ── eu-west-1: an AI team's experiment that nobody switched off ──────────
    if len(regions) > 1:
        r = regions[1]
        ec2, cw = (session.client(s, region_name=r) for s in ("ec2", "cloudwatch"))
        _, subs = _vpc(ec2, r)
        AMIS[r] = _ami(ec2, r)
        ec2.create_volume(
            Size=1000,
            VolumeType="st1",
            AvailabilityZone=f"{r}a",
            TagSpecifications=[{"ResourceType": "volume", "Tags": _tags(Name="training-data-copy", owner="ml-team")}],
        )
        ec2.allocate_address(Domain="vpc")
        gpu = _instance(ec2, "g5.xlarge", subs[0], Name="llm-finetune-sandbox", owner="ml-team")
        _cpu(cw, gpu, 0.8)
        eip = ec2.allocate_address(Domain="vpc")["AllocationId"]
        ec2.create_nat_gateway(SubnetId=subs[0], AllocationId=eip)
    planted["regions"] = list(regions)
    return planted


def cost_history(days: int = 21) -> tuple[list[tuple[str, float]], dict]:
    """Daily spend with a spike on the last day, as Cost Explorer would return it."""
    base = [412, 405, 398, 421, 417, 409, 402, 415, 420, 411, 399, 418, 414, 407, 410, 403, 416, 412, 408, 419]
    end = datetime.now(UTC).date()
    series = [((end - timedelta(days=days - i)).isoformat(), float(v)) for i, v in enumerate(base[: days - 1])]
    series.append(((end - timedelta(days=1)).isoformat(), 693.0))
    by_service = {
        "Amazon Elastic Compute Cloud - Compute": 236.0,
        "Amazon Bedrock": 301.0,
        "Amazon Relational Database Service": 88.0,
        "Amazon Simple Storage Service": 41.0,
        "Other": 27.0,
    }
    return series, by_service
