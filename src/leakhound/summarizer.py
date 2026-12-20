"""Plain-English summary. Uses Amazon Bedrock when a model is set, else a built-in template."""

from __future__ import annotations

import json
import logging

from .models import Finding

log = logging.getLogger(__name__)

NAMES = {
    "unattached_ebs": "unattached disks",
    "idle_eip": "unused public IPs",
    "old_snapshot": "old snapshots",
    "gp2_to_gp3": "disks still on gp2 (move to gp3)",
    "stopped_instance": "long-stopped servers",
    "idle_nat_gateway": "idle NAT gateways",
    "idle_load_balancer": "idle load balancers",
    "idle_instance": "idle servers",
}

PROMPT = """You are a FinOps engineer writing to an engineering manager.
Write a short summary (max 130 words) of this AWS cost-leak scan in plain English:
1) one sentence with the total monthly and yearly waste,
2) three bullet points: the biggest leaks and the exact action for each,
3) one sentence on what can be fixed safely with one click.
Do not invent numbers. Only use the data below.

DATA:
{data}"""


def template_summary(totals: dict, findings: list[Finding], anomaly: dict | None = None) -> str:
    if not findings:
        text = "No cost leaks found today. Nice and clean."
    else:
        lines = [f"LeakHound found {totals['findings']} cost leaks worth about ${totals['monthly_saving']:,.2f} per month (${totals['yearly_saving']:,.0f} per year)."]
        for kind, v in list(totals["by_kind"].items())[:3]:
            lines.append(f"- {v['count']} {NAMES.get(kind, kind)}: ${v['saving']:,.2f}/month")
        lines.append(f"{totals['auto_fixable']} of them can be fixed safely with one approval click.")
        text = "\n".join(lines)
    if anomaly:
        text += f"\nSpend alert: {anomaly['date']} cost ${anomaly['spend']:,.2f}, ${anomaly['delta']:,.2f} above the normal ${anomaly['baseline']:,.2f}" + (
            f" (driven by {anomaly['driver']})." if anomaly.get("driver") else "."
        )
    return text


def summarize(totals: dict, findings: list[Finding], anomaly: dict | None, model_id: str = "", bedrock=None) -> tuple[str, str]:
    """Returns (text, source) where source is 'bedrock' or 'template'."""
    if not model_id or bedrock is None:
        return template_summary(totals, findings, anomaly), "template"
    data = {
        "totals": totals,
        "top_findings": [{k: f.to_dict()[k] for k in ("kind", "region", "resource_id", "title", "est_monthly_saving", "action", "owner")} for f in findings[:12]],
        "spend_anomaly": anomaly,
    }
    try:
        resp = bedrock.converse(
            modelId=model_id,
            messages=[{"role": "user", "content": [{"text": PROMPT.format(data=json.dumps(data, default=str))}]}],
            inferenceConfig={"maxTokens": 400, "temperature": 0.2},
        )
        text = resp["output"]["message"]["content"][0]["text"].strip()
        return text, "bedrock"
    except Exception:  # AI is a nice-to-have, never a single point of failure
        log.exception("Bedrock summary failed, using template")
        return template_summary(totals, findings, anomaly), "template"
