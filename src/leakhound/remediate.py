"""Safe fixes. Only reversible or backed-up actions, only after approval, dry run by default."""

from __future__ import annotations

import logging

from .models import IGNORE_TAG, ignored, tags_to_dict

log = logging.getLogger(__name__)

SAFE_ACTIONS = {"snapshot_and_delete_volume", "release_address", "delete_snapshot", "migrate_to_gp3"}


def _tags_now(ec2, resource_id: str) -> dict:
    resp = ec2.describe_tags(Filters=[{"Name": "resource-id", "Values": [resource_id]}])
    return tags_to_dict([{"Key": t["Key"], "Value": t["Value"]} for t in resp.get("Tags", [])])


def execute(finding: dict, session, dry_run: bool = True, wait_seconds: int = 240) -> dict:
    action, rid, region = finding.get("action"), finding["resource_id"], finding["region"]
    if action not in SAFE_ACTIONS:
        return {"status": "skipped", "message": f"'{action}' is report-only. A person should decide."}
    ec2 = session.client("ec2", region_name=region)

    # Re-check live state: the world may have changed since the scan.
    if action != "release_address" and ignored(_tags_now(ec2, rid)):
        return {"status": "skipped", "message": f"Resource has the {IGNORE_TAG} tag."}

    if dry_run:
        return {"status": "dry_run", "message": f"Would run {action} on {rid} in {region}."}

    if action == "snapshot_and_delete_volume":
        vol = ec2.describe_volumes(VolumeIds=[rid])["Volumes"][0]
        if vol["State"] != "available":
            return {"status": "skipped", "message": "Volume is attached again. Nothing changed."}
        snap = ec2.create_snapshot(
            VolumeId=rid,
            Description=f"LeakHound backup of {rid} before delete",
            TagSpecifications=[{"ResourceType": "snapshot", "Tags": [{"Key": "leakhound:created", "Value": "true"}, {"Key": "leakhound:source-volume", "Value": rid}]}],
        )
        waiter = ec2.get_waiter("snapshot_completed")
        try:
            waiter.wait(SnapshotIds=[snap["SnapshotId"]], WaiterConfig={"Delay": 10, "MaxAttempts": max(1, wait_seconds // 10)})
        except Exception:
            return {"status": "pending", "message": f"Backup {snap['SnapshotId']} still running. Volume kept; approve again later."}
        ec2.delete_volume(VolumeId=rid)
        return {"status": "fixed", "message": f"Backed up to {snap['SnapshotId']} and deleted {rid}.", "backup": snap["SnapshotId"]}

    if action == "release_address":
        addr = ec2.describe_addresses(AllocationIds=[rid])["Addresses"][0]
        if addr.get("AssociationId"):
            return {"status": "skipped", "message": "Address is in use again. Nothing changed."}
        if ignored(tags_to_dict(addr.get("Tags"))):
            return {"status": "skipped", "message": f"Address has the {IGNORE_TAG} tag."}
        ec2.release_address(AllocationId=rid)
        return {"status": "fixed", "message": f"Released {addr.get('PublicIp')}."}

    if action == "delete_snapshot":
        ec2.delete_snapshot(SnapshotId=rid)
        return {"status": "fixed", "message": f"Deleted snapshot {rid}."}

    if action == "migrate_to_gp3":
        ec2.modify_volume(VolumeId=rid, VolumeType="gp3")
        return {"status": "fixed", "message": f"{rid} is moving to gp3 online. No downtime."}

    return {"status": "skipped", "message": "Unknown action."}
