"""Environment-based configuration. All variables use the CLOUDPULSE_ prefix."""

from __future__ import annotations

from enum import StrEnum
from functools import cached_property
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from cloudpulse_core.models import OperatingMode


class StorageBackend(StrEnum):
    DYNAMODB = "dynamodb"
    MEMORY = "memory"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CLOUDPULSE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mode: OperatingMode = OperatingMode.DEMO
    env: Literal["local", "test", "dev", "demo", "prod"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3100"]
    )

    storage_backend: StorageBackend = StorageBackend.DYNAMODB
    dynamodb_table: str = Field(default="cloudpulse-local", min_length=3, max_length=255)
    dynamodb_endpoint: str | None = Field(
        default=None, description="Set for DynamoDB Local; leave unset to use real AWS."
    )
    dynamodb_auto_create: bool | None = Field(
        default=None,
        description="Create the table on startup. Defaults to true only for local/test.",
    )
    simulation_seed: int = Field(
        default=42, description="DEMO mode: the same seed always produces the same data."
    )
    aws_region: str = Field(
        default="us-east-1", validation_alias=AliasChoices("CLOUDPULSE_AWS_REGION", "AWS_REGION")
    )
    aws_timeout_seconds: float = Field(default=5.0, gt=0, le=60)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @field_validator("dynamodb_endpoint", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @cached_property
    def auto_create_table(self) -> bool:
        if self.dynamodb_auto_create is not None:
            return self.dynamodb_auto_create
        return self.env in {"local", "test"}
