"""Monthly price estimates (USD, us-east-1 on-demand list prices).

These are estimates for ranking and reporting. Other regions differ by a few
percent. Override any value with the PRICE_OVERRIDES environment variable
(JSON), for example: {"NAT_GATEWAY_MONTH": 37.96}.
"""

import json
import os

HOURS_PER_MONTH = 730

EBS_GB_MONTH = {
    "gp2": 0.10,
    "gp3": 0.08,
    "io1": 0.125,
    "io2": 0.125,
    "st1": 0.045,
    "sc1": 0.015,
    "standard": 0.05,
}
SNAPSHOT_GB_MONTH = 0.05
PUBLIC_IPV4_MONTH = round(0.005 * HOURS_PER_MONTH, 2)  # idle Elastic IP
NAT_GATEWAY_MONTH = round(0.045 * HOURS_PER_MONTH, 2)  # hourly charge only
LOAD_BALANCER_MONTH = round(0.0225 * HOURS_PER_MONTH, 2)  # ALB / NLB hourly charge only

EC2_HOURLY = {
    "t3.micro": 0.0104,
    "t3.small": 0.0208,
    "t3.medium": 0.0416,
    "t3.large": 0.0832,
    "t3.xlarge": 0.1664,
    "m5.large": 0.096,
    "m5.xlarge": 0.192,
    "m6i.large": 0.096,
    "m6i.xlarge": 0.192,
    "m7g.large": 0.0816,
    "c5.large": 0.085,
    "c6i.xlarge": 0.17,
    "r5.large": 0.126,
    "g5.xlarge": 1.006,
}
DEFAULT_EC2_HOURLY = 0.10

_overrides = json.loads(os.environ.get("PRICE_OVERRIDES", "{}") or "{}")
for _name, _value in _overrides.items():
    if _name in globals() and isinstance(globals()[_name], (int, float)):
        globals()[_name] = float(_value)


def ebs_month(volume_type: str, size_gb: int) -> float:
    return round(EBS_GB_MONTH.get(volume_type, EBS_GB_MONTH["gp2"]) * size_gb, 2)


def ec2_month(instance_type: str) -> float:
    return round(EC2_HOURLY.get(instance_type, DEFAULT_EC2_HOURLY) * HOURS_PER_MONTH, 2)
