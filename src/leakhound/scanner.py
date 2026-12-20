"""Runs every detector in every region and returns findings sorted by saving."""

from __future__ import annotations

import logging

import boto3

from . import detectors as d
from .models import Finding

log = logging.getLogger(__name__)


def scan_region(session: boto3.session.Session, region: str, cfg: d.ScanConfig) -> tuple[list[Finding], list[str]]:
    ec2 = session.client("ec2", region_name=region)
    cw = session.client("cloudwatch", region_name=region)
    elbv2 = session.client("elbv2", region_name=region)
    jobs = [
        ("unattached_ebs", lambda: d.unattached_volumes(ec2, region, cfg)),
        ("idle_eip", lambda: d.idle_elastic_ips(ec2, region, cfg)),
        ("old_snapshot", lambda: d.old_snapshots(ec2, region, cfg)),
        ("gp2_to_gp3", lambda: d.gp2_volumes(ec2, region, cfg)),
        ("stopped_instance", lambda: d.stopped_instances(ec2, region, cfg)),
        ("idle_nat_gateway", lambda: d.idle_nat_gateways(ec2, cw, region, cfg)),
        ("idle_load_balancer", lambda: d.idle_load_balancers(elbv2, cw, region, cfg)),
        ("idle_instance", lambda: d.idle_instances(ec2, cw, region, cfg)),
    ]
    findings, errors = [], []
    for name, job in jobs:
        try:
            findings.extend(job())
        except Exception as exc:  # one broken detector must not stop the scan
            log.exception("detector %s failed in %s", name, region)
            errors.append(f"{region}/{name}: {exc.__class__.__name__}: {exc}")
    return findings, errors


def scan(regions: list[str], cfg: d.ScanConfig | None = None, session: boto3.session.Session | None = None):
    cfg = cfg or d.ScanConfig()
    session = session or boto3.session.Session()
    findings, errors = [], []
    for region in regions:
        f, e = scan_region(session, region, cfg)
        findings.extend(f)
        errors.extend(e)
    findings.sort(key=lambda f: f.est_monthly_saving, reverse=True)
    return findings, errors


def totals(findings: list[Finding]) -> dict:
    by_kind: dict[str, dict] = {}
    for f in findings:
        k = by_kind.setdefault(f.kind, {"count": 0, "saving": 0.0})
        k["count"] += 1
        k["saving"] = round(k["saving"] + f.est_monthly_saving, 2)
    monthly = round(sum(f.est_monthly_saving for f in findings), 2)
    return {
        "findings": len(findings),
        "monthly_saving": monthly,
        "yearly_saving": round(monthly * 12, 2),
        "auto_fixable": sum(1 for f in findings if f.action),
        "by_kind": dict(sorted(by_kind.items(), key=lambda kv: kv[1]["saving"], reverse=True)),
    }
