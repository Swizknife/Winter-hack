from collections.abc import Iterator

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.app.contracts.errors import ApiError, ErrorCode
from backend.app.core.settings import Settings
from backend.app.main import create_app

ORIGIN = "http://localhost:5173"
GOOD = {"Origin": ORIGIN}


class Payload(BaseModel):
    n: int


@pytest.fixture
def settings() -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None, pipeline_mode="fixture", queue_mode="local", app_origin=ORIGIN
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    app = create_app(settings)

    @app.get("/t/boom")
    async def boom() -> None:
        raise RuntimeError("secret-xyz internal detail")

    @app.get("/t/api-error")
    async def api_error() -> None:
        raise ApiError(ErrorCode.VERSION_CONFLICT, "stale", details={"currentVersion": 4})

    @app.get("/t/rate")
    async def rate() -> None:
        raise ApiError(ErrorCode.RATE_LIMITED, "slow down", details={"retryAfterS": 7})

    @app.get("/t/throttle")
    async def throttle() -> None:
        raise ClientError(
            {"Error": {"Code": "ThrottlingException", "Message": "arn:aws:x"}}, "Query"
        )

    @app.get("/t/denied")
    async def denied() -> None:
        err = {"Code": "AccessDeniedException", "Message": "arn:aws:dynamodb:::table/secret-table"}
        raise ClientError({"Error": err}, "GetItem")

    @app.get("/t/botocore")
    async def botocore_down() -> None:
        raise EndpointConnectionError(endpoint_url="https://internal.example")

    @app.post("/t/validate")
    async def validate(body: Payload) -> dict[str, int]:
        return {"n": body.n}

    @app.post("/t/body")
    async def body(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    @app.get("/t/items/{item_id}")
    async def item(item_id: str) -> dict[str, str]:
        return {"id": item_id}

    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
