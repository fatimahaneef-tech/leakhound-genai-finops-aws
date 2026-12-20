"""Daily spend anomaly detection on Cost Explorer data (robust z-score)."""

from __future__ import annotations

import statistics
from datetime import date, timedelta


def detect(series: list[tuple[str, float]], baseline_days: int = 14, z_threshold: float = 3.0, min_delta: float = 10.0) -> dict | None:
    """series = [(YYYY-MM-DD, usd), ...] oldest first. Looks at the last day against the days before it.

    Uses the median and MAD so one past spike does not hide the next one.
    """
    if len(series) < baseline_days + 1:
        return None
    base = [v for _, v in series[-baseline_days - 1 : -1]]
    day, value = series[-1]
    median = statistics.median(base)
    mad = statistics.median([abs(v - median) for v in base]) or 0.01
    z = 0.6745 * (value - median) / mad
    delta = value - median
    if z < z_threshold or delta < min_delta:
        return None
    return {
        "date": day,
        "spend": round(value, 2),
        "baseline": round(median, 2),
        "delta": round(delta, 2),
        "z": round(z, 1),
        "pct": round(100 * delta / median, 0) if median else None,
    }


def fetch_daily_spend(ce, days: int = 21, today: date | None = None) -> tuple[list[tuple[str, float]], dict]:
    """Returns the daily total and, for the last day, spend by service. Each call costs $0.01."""
    today = today or date.today()
    start = (today - timedelta(days=days)).isoformat()
    resp = ce.get_cost_and_usage(
        TimePeriod={"Start": start, "End": today.isoformat()},
        Granularity="DAILY",
        Metrics=["UnblendedCost"],
        GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
    )
    series, last_by_service = [], {}
    for r in resp["ResultsByTime"]:
        total = sum(float(g["Metrics"]["UnblendedCost"]["Amount"]) for g in r.get("Groups", []))
        series.append((r["TimePeriod"]["Start"], round(total, 2)))
        last_by_service = {g["Keys"][0]: round(float(g["Metrics"]["UnblendedCost"]["Amount"]), 2) for g in r.get("Groups", [])}
    return series, last_by_service


def top_driver(last_by_service: dict, previous_by_service: dict | None = None) -> str | None:
    if not last_by_service:
        return None
    if previous_by_service:
        return max(last_by_service, key=lambda s: last_by_service[s] - previous_by_service.get(s, 0))
    return max(last_by_service, key=last_by_service.get)
