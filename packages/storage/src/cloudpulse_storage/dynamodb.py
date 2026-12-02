"""DynamoDB repository (single-table design).

Key layout (see docs/data-model.md):

    PK      = "<entity>#<id>"          SK     = "#"
    GSI1PK  = "<entity>"               GSI1SK = "<timestamp>#<id>"   -> list by type
    GSI2PK  = "<entity>#p#<parent>"    GSI2SK = "<timestamp>#<id>"   -> list by parent (sparse)

The entity body is stored as a JSON string in ``data``; filterable attributes are
copied to ``f_<name>`` so list queries can use FilterExpressions.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel

from cloudpulse_storage.errors import (
    AlreadyExistsError,
    InvalidCursorError,
    NotFoundError,
    StorageUnavailableError,
    VersionConflictError,
)
from cloudpulse_storage.pagination import Page, PageRequest, decode_cursor, encode_cursor
from cloudpulse_storage.repository import Repository
from cloudpulse_storage.specs import EntitySpec

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient
    from mypy_boto3_dynamodb.type_defs import AttributeValueTypeDef

_SK = "#"
_FILTERED_PAGE_READ = 100

GSI_TYPE = "gsi1-by-type"
GSI_PARENT = "gsi2-by-parent"


def create_client(
    region: str, endpoint_url: str | None = None, timeout_seconds: float = 5.0
) -> DynamoDBClient:
    """Build a DynamoDB client with bounded timeouts and standard retries.

    When ``endpoint_url`` points at DynamoDB Local, placeholder credentials are
    used because DynamoDB Local requires *some* credentials but ignores them.
    """
    config = Config(
        connect_timeout=timeout_seconds,
        read_timeout=timeout_seconds,
        retries={"max_attempts": 3, "mode": "standard"},
    )
    kwargs: dict[str, Any] = {"region_name": region, "config": config}
    if endpoint_url:
        kwargs |= {
            "endpoint_url": endpoint_url,
            "aws_access_key_id": "local",
            "aws_secret_access_key": "local",
        }
    client: DynamoDBClient = boto3.client("dynamodb", **kwargs)
    return client


def ensure_table(client: DynamoDBClient, table_name: str) -> bool:
    """Create the CloudPulse table if missing (local/dev only; Terraform owns AWS).

    Returns True if the table was created.
    """
    try:
        client.describe_table(TableName=table_name)
        return False
    except client.exceptions.ResourceNotFoundException:
        pass
    string_attrs = ["PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK"]
    client.create_table(
        TableName=table_name,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": a, "AttributeType": "S"} for a in string_attrs],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": GSI_TYPE,
                "KeySchema": [
                    {"AttributeName": "GSI1PK", "KeyType": "HASH"},
                    {"AttributeName": "GSI1SK", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
            {
                "IndexName": GSI_PARENT,
                "KeySchema": [
                    {"AttributeName": "GSI2PK", "KeyType": "HASH"},
                    {"AttributeName": "GSI2SK", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            },
        ],
    )
    client.get_waiter("table_exists").wait(TableName=table_name)
    return True


def _s(value: str) -> AttributeValueTypeDef:
    return {"S": value}


class DynamoDBRepository[T: BaseModel](Repository[T]):
    def __init__(self, spec: EntitySpec[T], client: DynamoDBClient, table_name: str) -> None:
        super().__init__(spec)
        self._client = client
        self._table = table_name

    # -- keys ---------------------------------------------------------------

    def _pk(self, entity_id: str) -> str:
        return f"{self.spec.name}#{entity_id}"

    def _parent_pk(self, parent_id: str) -> str:
        return f"{self.spec.name}#p#{parent_id}"

    def _to_item(self, entity: T) -> dict[str, AttributeValueTypeDef]:
        entity_id = self.spec.entity_id(entity)
        sort_key = self.spec.sort_key(entity)
        item: dict[str, AttributeValueTypeDef] = {
            "PK": _s(self._pk(entity_id)),
            "SK": _s(_SK),
            "GSI1PK": _s(self.spec.name),
            "GSI1SK": _s(sort_key),
            "entity": _s(self.spec.name),
            "version": {"N": str(self.spec.version(entity))},
            "data": _s(entity.model_dump_json()),
        }
        parent = self.spec.parent(entity)
        if parent:
            item["GSI2PK"] = _s(self._parent_pk(parent))
            item["GSI2SK"] = _s(sort_key)
        for name, value in self.spec.filters(entity).items():
            item[f"f_{name}"] = _s(value)
        return item

    def _from_item(self, item: Mapping[str, Any]) -> T:
        return self.spec.model.model_validate(json.loads(item["data"]["S"]))

    # -- operations ---------------------------------------------------------

    def create(self, entity: T) -> T:
        try:
            self._client.put_item(
                TableName=self._table,
                Item=self._to_item(entity),
                ConditionExpression="attribute_not_exists(PK)",
            )
        except ClientError as exc:
            if _code(exc) == "ConditionalCheckFailedException":
                raise AlreadyExistsError(self.spec.name, self.spec.entity_id(entity)) from exc
            raise StorageUnavailableError(str(exc)) from exc
        except BotoCoreError as exc:
            raise StorageUnavailableError(str(exc)) from exc
        return entity

    def get(self, entity_id: str) -> T:
        try:
            response = self._client.get_item(
                TableName=self._table,
                Key={"PK": _s(self._pk(entity_id)), "SK": _s(_SK)},
                ConsistentRead=True,
            )
        except (ClientError, BotoCoreError) as exc:
            raise StorageUnavailableError(str(exc)) from exc
        item = response.get("Item")
        if not item:
            raise NotFoundError(self.spec.name, entity_id)
        return self._from_item(item)

    def update(self, entity: T) -> T:
        entity_id = self.spec.entity_id(entity)
        stored = self._bumped(entity)
        condition = "attribute_exists(PK)"
        values: dict[str, AttributeValueTypeDef] = {}
        if self.spec.versioned:
            condition += " AND version = :expected"
            values[":expected"] = {"N": str(self.spec.version(entity))}
        params: dict[str, Any] = {
            "TableName": self._table,
            "Item": self._to_item(stored),
            "ConditionExpression": condition,
        }
        if values:
            params["ExpressionAttributeValues"] = values
        try:
            self._client.put_item(**params)
        except ClientError as exc:
            if _code(exc) == "ConditionalCheckFailedException":
                self.get(entity_id)  # raises NotFoundError if it does not exist
                raise VersionConflictError(
                    self.spec.name, entity_id, self.spec.version(entity)
                ) from exc
            raise StorageUnavailableError(str(exc)) from exc
        except BotoCoreError as exc:
            raise StorageUnavailableError(str(exc)) from exc
        return stored

    def list(
        self, page: PageRequest | None = None, filters: Mapping[str, str] | None = None
    ) -> Page[T]:
        return self._query(GSI_TYPE, "GSI1PK", "GSI1SK", self.spec.name, page, filters)

    def list_by_parent(
        self,
        parent_id: str,
        page: PageRequest | None = None,
        filters: Mapping[str, str] | None = None,
    ) -> Page[T]:
        return self._query(
            GSI_PARENT, "GSI2PK", "GSI2SK", self._parent_pk(parent_id), page, filters
        )

    def ping(self) -> None:
        try:
            status = self._client.describe_table(TableName=self._table)["Table"].get("TableStatus")
        except (ClientError, BotoCoreError) as exc:
            raise StorageUnavailableError(str(exc)) from exc
        if status not in {"ACTIVE", "UPDATING"}:
            raise StorageUnavailableError(f"table {self._table} is {status}")

    def _query(
        self,
        index: str,
        hash_attr: str,
        range_attr: str,
        hash_value: str,
        page: PageRequest | None,
        filters: Mapping[str, str] | None,
    ) -> Page[T]:
        page = page or PageRequest()
        wanted = self._check_filters(filters)

        params: dict[str, Any] = {
            "TableName": self._table,
            "IndexName": index,
            "KeyConditionExpression": "#h = :h",
            "ExpressionAttributeNames": {"#h": hash_attr},
            "ExpressionAttributeValues": {":h": _s(hash_value)},
            "ScanIndexForward": False,
            # Read one extra item so we know whether another page exists.
            "Limit": _FILTERED_PAGE_READ if wanted else page.limit + 1,
        }
        if wanted:
            clauses = []
            for i, (name, value) in enumerate(sorted(wanted.items())):
                params["ExpressionAttributeNames"][f"#f{i}"] = f"f_{name}"
                params["ExpressionAttributeValues"][f":f{i}"] = _s(value)
                clauses.append(f"#f{i} = :f{i}")
            params["FilterExpression"] = " AND ".join(clauses)
        if page.cursor:
            sort_key = decode_cursor(page.cursor)
            entity_id = sort_key.rsplit("#", 1)[-1]
            params["ExclusiveStartKey"] = {
                "PK": _s(self._pk(entity_id)),
                "SK": _s(_SK),
                hash_attr: _s(hash_value),
                range_attr: _s(sort_key),
            }

        collected: list[dict[str, Any]] = []
        try:
            while len(collected) <= page.limit:
                response = self._client.query(**params)
                collected.extend(response.get("Items", []))
                last = response.get("LastEvaluatedKey")
                if not last:
                    break
                params["ExclusiveStartKey"] = last
        except ClientError as exc:
            if _code(exc) == "ValidationException" and page.cursor:
                raise InvalidCursorError() from exc
            raise StorageUnavailableError(str(exc)) from exc
        except BotoCoreError as exc:
            raise StorageUnavailableError(str(exc)) from exc

        items = [self._from_item(i) for i in collected[: page.limit]]
        has_more = len(collected) > page.limit
        cursor = encode_cursor(self.spec.sort_key(items[-1])) if has_more and items else None
        return Page(items=items, next_cursor=cursor)


def _code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))
