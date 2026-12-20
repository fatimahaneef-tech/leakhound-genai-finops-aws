"""Sends the daily summary to SNS (email) and, optionally, a Slack webhook."""

from __future__ import annotations

import json
import logging
import urllib.request

log = logging.getLogger(__name__)


def send_sns(sns, topic_arn: str, subject: str, body: str) -> None:
    sns.publish(TopicArn=topic_arn, Subject=subject[:99], Message=body)


def send_slack(webhook_url: str, text: str) -> None:
    if not webhook_url.startswith("https://hooks.slack.com/"):
        log.warning("Slack webhook ignored: not a hooks.slack.com URL")
        return
    req = urllib.request.Request(webhook_url, data=json.dumps({"text": text}).encode(), headers={"Content-Type": "application/json"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
        resp.read()
