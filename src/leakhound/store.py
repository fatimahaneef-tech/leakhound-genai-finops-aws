"""Findings history in DynamoDB (one item per finding, expires after 90 days)."""

from __future__ import annotations

import time
from decimal import Decimal

TTL_DAYS = 90


def _clean(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if v is not None and v != {}}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def save_findings(table, findings: list[dict], run_id: str) -> None:
    expires = int(time.time()) + TTL_DAYS * 86400
    with table.batch_writer(overwrite_by_pkeys=["finding_id"]) as batch:
        for f in findings:
            item = _clean({**f, "run_id": run_id, "status": "open", "expires_at": expires})
            batch.put_item(Item=item)


def get_finding(table, finding_id: str) -> dict | None:
    item = table.get_item(Key={"finding_id": finding_id}).get("Item")
    if not item:
        return None
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in item.items()}


def set_status(table, finding_id: str, status: str, message: str) -> None:
    table.update_item(
        Key={"finding_id": finding_id},
        UpdateExpression="SET #s = :s, last_message = :m, updated_at = :t",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": status, ":m": message, ":t": int(time.time())},
    )
