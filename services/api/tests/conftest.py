from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from cloudpulse_api.main import create_app
from cloudpulse_api.settings import Settings, StorageBackend
from cloudpulse_storage import Repositories, memory_repositories


def make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "env": "test",
        "storage_backend": StorageBackend.MEMORY,
        "log_json": True,
        "_env_file": None,
    }
    return Settings(**(base | overrides))  # type: ignore[arg-type]


@pytest.fixture
def repositories() -> Repositories:
    return memory_repositories()


@pytest.fixture
def client(repositories: Repositories) -> Iterator[TestClient]:
    app = create_app(make_settings(), repositories)
    with TestClient(app) as c:
        yield c
