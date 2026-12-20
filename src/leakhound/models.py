from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

IGNORE_TAG = "leakhound:ignore"


@dataclass
class Finding:
    kind: str
    region: str
    resource_id: str
    title: str
    detail: str
    monthly_cost: float
    est_monthly_saving: float
    action: str | None = None
    owner: str = "unknown"
    tags: dict = field(default_factory=dict)
    found_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))

    @property
    def finding_id(self) -> str:
        raw = f"{self.kind}|{self.region}|{self.resource_id}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    @property
    def severity(self) -> str:
        if self.est_monthly_saving >= 100:
            return "high"
        if self.est_monthly_saving >= 20:
            return "medium"
        return "low"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["finding_id"] = self.finding_id
        data["severity"] = self.severity
        return data


def tags_to_dict(tag_list: list | None) -> dict:
    return {t["Key"]: t["Value"] for t in (tag_list or [])}


def owner_of(tags: dict) -> str:
    for key in ("owner", "Owner", "team", "Team"):
        if tags.get(key):
            return tags[key]
    return "unknown"


def ignored(tags: dict) -> bool:
    return str(tags.get(IGNORE_TAG, "")).lower() in ("1", "true", "yes")
