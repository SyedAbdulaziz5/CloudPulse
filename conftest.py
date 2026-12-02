"""Shared pytest fixtures.

DynamoDB integration tests run against DynamoDB Local (``make up``). If it is not
reachable they are *skipped with a visible reason* locally, and *fail* in CI,
where ``CLOUDPULSE_REQUIRE_INTEGRATION=1`` is set, so they can never be skipped
silently.
"""

from __future__ import annotations

import os
import socket
import uuid
from collections.abc import Iterator
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import pytest

from cloudpulse_storage.dynamodb import create_client, ensure_table

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient

DYNAMODB_ENDPOINT = os.environ.get("CLOUDPULSE_TEST_DYNAMODB_ENDPOINT", "http://localhost:8001")
REQUIRE_INTEGRATION = os.environ.get("CLOUDPULSE_REQUIRE_INTEGRATION") == "1"


def _reachable(url: str) -> bool:
    parsed = urlparse(url)
    try:
        with socket.create_connection((parsed.hostname or "localhost", parsed.port or 80), 1):
            return True
    except OSError:
        return False


@pytest.fixture(scope="session")
def dynamodb_endpoint() -> str:
    if not _reachable(DYNAMODB_ENDPOINT):
        message = f"DynamoDB Local not reachable at {DYNAMODB_ENDPOINT} (run `make up`)"
        if REQUIRE_INTEGRATION:
            pytest.fail(message)
        pytest.skip(message)
    return DYNAMODB_ENDPOINT


@pytest.fixture(scope="session")
def dynamodb_client(dynamodb_endpoint: str) -> DynamoDBClient:
    return create_client(region="us-east-1", endpoint_url=dynamodb_endpoint, timeout_seconds=5)


@pytest.fixture
def dynamodb_table(dynamodb_client: DynamoDBClient) -> Iterator[str]:
    """A fresh, uniquely named table per test, deleted afterwards."""
    name = f"cloudpulse-test-{uuid.uuid4().hex[:12]}"
    ensure_table(dynamodb_client, name)
    yield name
    dynamodb_client.delete_table(TableName=name)
