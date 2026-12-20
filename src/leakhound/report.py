"""Builds the HTML report people open from the alert, and a JSON copy for tools."""

from __future__ import annotations

import html
import json

from .summarizer import NAMES

ACTION_LABEL = {
    "snapshot_and_delete_volume": "Back up and delete",
    "release_address": "Release IP",
    "delete_snapshot": "Delete snapshot",
    "migrate_to_gp3": "Move to gp3",
}

CSS = """
*{box-sizing:border-box}body{margin:0;font-family:Inter,-apple-system,Segoe UI,Roboto,Arial,sans-serif;background:#F4F6FB;color:#121A33}
.wrap{max-width:1120px;margin:0 auto;padding:40px 32px 64px}
.top{display:flex;justify-content:space-between;align-items:flex-end;gap:24px;margin-bottom:28px}
.brand{font-weight:800;font-size:28px;letter-spacing:-.5px}.brand span{color:#F2542D}
.meta{color:#5B6785;font-size:14px;text-align:right;line-height:1.5}
.kpis{display:grid;grid-template-columns:1.4fr 1fr 1fr 1fr;gap:16px;margin-bottom:20px}
.kpi{background:#fff;border:1px solid #E3E8F2;border-radius:16px;padding:20px 22px}
.kpi.hero{background:#121A33;color:#fff;border:none}
.kpi .l{font-size:12px;letter-spacing:1.5px;text-transform:uppercase;color:#5B6785;font-weight:700}
.kpi.hero .l{color:#FFB199}.kpi .v{font-size:34px;font-weight:800;margin-top:8px;letter-spacing:-1px}
.kpi.hero .v{font-size:42px;color:#fff}.kpi .s{font-size:13px;color:#5B6785;margin-top:4px}.kpi.hero .s{color:#C9D2EA}
.grid{display:grid;grid-template-columns:1.25fr 1fr;gap:16px;margin-bottom:20px}
.card{background:#fff;border:1px solid #E3E8F2;border-radius:16px;padding:22px 24px}
.card h2{font-size:15px;margin:0 0 14px;letter-spacing:.2px}
.ai{white-space:pre-wrap;line-height:1.55;font-size:14.5px}
.pill{display:inline-block;font-size:11px;font-weight:700;letter-spacing:1px;text-transform:uppercase;border-radius:999px;padding:3px 10px;margin-left:8px;vertical-align:middle}
.pill.ai{background:#EEF2FF;color:#3A4FD6}.pill.tpl{background:#F1F3F8;color:#5B6785}
.bar{display:grid;grid-template-columns:170px 1fr 84px;gap:10px;align-items:center;margin:9px 0;font-size:13.5px}
.track{background:#EEF1F7;border-radius:6px;height:12px;overflow:hidden}.fill{background:#F2542D;height:100%;border-radius:6px}
.amt{text-align:right;font-weight:700}
.alert{background:#FFF4EF;border:1px solid #FFCDBA;border-radius:16px;padding:16px 20px;margin-bottom:20px;font-size:14.5px}
.alert b{color:#B8350F}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th{text-align:left;font-size:11.5px;letter-spacing:1px;text-transform:uppercase;color:#5B6785;padding:10px 10px;border-bottom:2px solid #E3E8F2}
td{padding:11px 10px;border-bottom:1px solid #EEF1F7;vertical-align:top}
td.num{text-align:right;font-weight:700;white-space:nowrap}
.sev{font-size:11px;font-weight:800;letter-spacing:.8px;text-transform:uppercase;padding:3px 8px;border-radius:6px}
.sev.high{background:#FDE2DB;color:#A42B0A}.sev.medium{background:#FFF1CC;color:#7A5300}.sev.low{background:#E8EEF9;color:#3B4A6B}
.id{font-family:ui-monospace,Menlo,monospace;font-size:12px;color:#5B6785}
.btn{display:inline-block;background:#121A33;color:#fff;text-decoration:none;font-weight:700;font-size:12.5px;padding:7px 12px;border-radius:8px;white-space:nowrap}
.muted{color:#5B6785;font-size:12.5px}.foot{margin-top:22px;color:#5B6785;font-size:12.5px}
"""


def _money(v: float) -> str:
    return f"${v:,.2f}"


def render_html(result: dict, links: dict | None = None) -> str:
    links = links or {}
    t = result["totals"]
    rows = []
    for f in result["findings"]:
        action = ""
        if f.get("action"):
            label = ACTION_LABEL.get(f["action"], f["action"])
            url = links.get(f["finding_id"])
            action = f'<a class="btn" href="{html.escape(url)}">{label}</a>' if url else f'<span class="muted">{label} (needs approval link)</span>'
        else:
            action = '<span class="muted">Review by owner</span>'
        rows.append(
            f"<tr><td><span class='sev {f['severity']}'>{f['severity']}</span></td>"
            f"<td><b>{html.escape(f['title'])}</b><br><span class='muted'>{html.escape(f['detail'])}</span><br>"
            f"<span class='id'>{html.escape(f['resource_id'])} · {html.escape(f['region'])} · owner: {html.escape(f.get('owner', 'unknown'))}</span></td>"
            f"<td class='num'>{_money(f['est_monthly_saving'])}</td><td>{action}</td></tr>"
        )
    top = max([v["saving"] for v in t["by_kind"].values()] or [1]) or 1
    bars = (
        "".join(
            f"<div class='bar'><div>{html.escape(NAMES.get(k, k)[:1].upper() + NAMES.get(k, k)[1:])} <span class='muted'>×{v['count']}</span></div>"
            f"<div class='track'><div class='fill' style='width:{max(3, 100 * v['saving'] / top):.0f}%'></div></div>"
            f"<div class='amt'>{_money(v['saving'])}</div></div>"
            for k, v in t["by_kind"].items()
        )
        or "<p class='muted'>Nothing to show.</p>"
    )
    anomaly = result.get("anomaly")
    alert = ""
    if anomaly:
        driver = f" Biggest driver: <b>{html.escape(anomaly['driver'])}</b>." if anomaly.get("driver") else ""
        alert = (
            f"<div class='alert'><b>Spend spike on {anomaly['date']}:</b> {_money(anomaly['spend'])} vs a normal "
            f"{_money(anomaly['baseline'])} (+{_money(anomaly['delta'])}).{driver}</div>"
        )
    src = result.get("summary_source", "template")
    pill = "<span class='pill ai'>Amazon Bedrock</span>" if src == "bedrock" else "<span class='pill tpl'>built-in summary</span>"
    regions = ", ".join(result.get("regions", []))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LeakHound report · {html.escape(result["run_id"])}</title><style>{CSS}</style></head><body><div class="wrap">
<div class="top"><div class="brand">Leak<span>Hound</span> <span style="color:#5B6785;font-weight:600;font-size:16px">cost leak report</span></div>
<div class="meta">Account {html.escape(result.get("account", "unknown"))} · {html.escape(regions)}<br>Run {html.escape(result["run_id"])}</div></div>
<div class="kpis">
<div class="kpi hero"><div class="l">Waste found</div><div class="v">{_money(t["monthly_saving"])}<span style="font-size:18px;font-weight:600">/mo</span></div><div class="s">{_money(t["yearly_saving"])} per year</div></div>
<div class="kpi"><div class="l">Leaks</div><div class="v">{t["findings"]}</div><div class="s">across {len(result.get("regions", []))} regions</div></div>
<div class="kpi"><div class="l">One-click fixes</div><div class="v">{t["auto_fixable"]}</div><div class="s">safe, approval needed</div></div>
<div class="kpi"><div class="l">Detectors</div><div class="v">8</div><div class="s">{len(result.get("errors", []))} errors</div></div>
</div>
{alert}
<div class="grid"><div class="card"><h2>Summary {pill}</h2><div class="ai">{html.escape(result.get("summary", ""))}</div></div>
<div class="card"><h2>Where the money leaks</h2>{bars}</div></div>
<div class="card"><h2>All findings, biggest first</h2><table><thead><tr><th>Level</th><th>Leak</th><th style="text-align:right">Saving / mo</th><th>Fix</th></tr></thead>
<tbody>{"".join(rows) or "<tr><td colspan=4>No leaks found.</td></tr>"}</tbody></table></div>
<div class="foot">Estimates use us-east-1 on-demand list prices. Fix buttons open a confirmation page; nothing changes without a second click.
Add the tag <span class="id">leakhound:ignore=true</span> to any resource LeakHound should skip.</div>
</div></body></html>"""


def render_json(result: dict) -> str:
    return json.dumps(result, indent=2, default=str)
