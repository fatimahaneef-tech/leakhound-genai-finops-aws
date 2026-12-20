import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "demo")]
(ROOT / "tests" / ".no-amis.json").write_text("[]")
os.environ.update(
    {
        "MOTO_AMIS_PATH": str(ROOT / "tests" / ".no-amis.json"),
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
    }
)

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

from leakhound.detectors import ScanConfig  # noqa: E402

REGIONS = ("us-east-1", "eu-west-1")


@pytest.fixture
def session():
    with mock_aws():
        yield boto3.session.Session(region_name="us-east-1")


@pytest.fixture
def seeded(session):
    import seed

    seed.seed(session, REGIONS)
    return session


@pytest.fixture
def later():
    """Clock 120 days ahead for ages; real clock for CloudWatch windows."""
    return ScanConfig(now=datetime.now(UTC) + timedelta(days=120))


@pytest.fixture
def infra(session, monkeypatch):
    session.client("ssm").put_parameter(Name="/lh/secret", Type="SecureString", Value="s3cret")
    session.client("dynamodb").create_table(
        TableName="findings",
        BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "finding_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "finding_id", "AttributeType": "S"}],
    )
    session.client("s3").create_bucket(Bucket="reports")
    topic = session.client("sns").create_topic(Name="alerts")["TopicArn"]
    env = {
        "REGIONS": ",".join(REGIONS),
        "FINDINGS_TABLE": "findings",
        "REPORTS_BUCKET": "reports",
        "TOPIC_ARN": topic,
        "APPROVAL_SECRET_PARAM": "/lh/secret",
        "API_URL": "https://api.example.com",
        "ENABLE_COST_EXPLORER": "false",
        "DRY_RUN": "false",
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return env
