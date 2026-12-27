from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from expense_tracker.app import create_app

Upload = Callable[..., Any]


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(tmp_path / "test.db"), base_url="http://localhost") as client:
        yield client


@pytest.fixture
def upload(client: TestClient) -> Upload:
    """Upload CSV text and return the parsed response body."""

    def _upload(text: str, status: int = 200, **options: Any) -> Any:
        response = client.post(
            "/api/imports", files={"file": ("s.csv", text.encode())}, data=options
        )
        assert response.status_code == status, response.text
        return response.json()

    return _upload
