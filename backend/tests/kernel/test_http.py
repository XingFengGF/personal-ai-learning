"""TestClient coverage for health, meta, guard, dev headers and JWT."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from fastapi.testclient import TestClient

from app.kernel.errors import NotFound
from app.kernel.http.middleware import is_space_required
from app.modules.example.contracts import ExampleService


def test_health_is_200_and_has_request_id(client) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["request_id"] == response.headers["X-Request-Id"]


def test_meta_modules_contains_example_but_not_template(client) -> None:
    response = client.get("/api/v1/_meta/modules", headers={"X-Request-Id": "req-meta-1"})
    assert response.status_code == 200
    assert response.headers["X-Request-Id"] == "req-meta-1"
    modules = response.json()
    names = [module["name"] for module in modules]
    assert "example" in names
    assert "_template" not in names
    row = next(module for module in modules if module["name"] == "example")
    assert row["loaded"] is True
    assert row["prefix"] == "/api/v1/example"
    assert row["depends_on"] == []


def test_space_is_required_for_business_routes(client) -> None:
    response = client.get("/api/v1/example/ping")
    assert response.status_code == 401
    error = response.json()["error"]
    assert error["code"] == "space_required"
    assert error["request_id"] == response.headers["X-Request-Id"]


def test_identity_prefix_is_exempt_from_space_guard() -> None:
    # identity 自行校验成员与权限，登录等 pre-space 接口必须可用。
    assert is_space_required("/api/v1/identity/auth/login") is False
    assert is_space_required("/api/v1/identity") is False


def test_example_prefix_still_requires_space() -> None:
    # 普通业务路由不受 identity 放行影响，仍然要求 space。
    assert is_space_required("/api/v1/example/ping") is True


def test_identity_login_without_headers_is_not_space_required(client) -> None:
    # 不依赖 identity 的具体实现：这里可能是 404/405/422/401 凭证错误，
    # 唯一不允许的是被内核 space 守卫拦下的 space_required。
    response = client.get("/api/v1/identity/auth/login")
    body = response.json()
    error = body.get("error") if isinstance(body, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    assert code != "space_required"


def test_example_service_is_registered_during_lifespan(client, app) -> None:
    assert app.state.services.has(ExampleService)
    service = app.state.ctx.with_module("test").get_service(ExampleService)
    assert service.greeting().message == "example module is alive"


def test_example_route_works_without_lifespan(app) -> None:
    test_client = TestClient(app)
    try:
        response = test_client.get(
            "/api/v1/example/ping",
            headers={
                "X-Space-Id": str(uuid4()),
                "X-User-Id": str(uuid4()),
            },
        )
    finally:
        test_client.close()
    assert response.status_code == 200
    assert response.json()["pong"] is True


def test_dev_headers_inject_context(client) -> None:
    user_id = uuid4()
    space_id = uuid4()
    response = client.get(
        "/api/v1/example/ping",
        headers={
            "X-User-Id": str(user_id),
            "X-Space-Id": str(space_id),
            "X-Role": "owner",
            "X-Request-Id": "dev-req-42",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["pong"] is True
    assert body["module"] == {
        "name": "example",
        "version": "0.1.0",
        "prefix": "/api/v1/example",
    }
    assert body["context"] == {
        "user_id": str(user_id),
        "space_id": str(space_id),
        "role": "owner",
        "request_id": "dev-req-42",
        "trace_id": "dev-req-42",
    }
    assert body["service_message"] == "example module is alive"


def test_invalid_dev_uuid_is_401(client) -> None:
    response = client.get(
        "/api/v1/example/ping",
        headers={"X-Space-Id": "not-a-uuid"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_dev_header"


def test_bearer_jwt_is_decoded(client, settings) -> None:
    user_id = uuid4()
    space_id = uuid4()
    token = jwt.encode(
        {
            "sub": str(user_id),
            "space_id": str(space_id),
            "role": "member",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    response = client.get(
        "/api/v1/example/ping",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    context = response.json()["context"]
    assert context["user_id"] == str(user_id)
    assert context["space_id"] == str(space_id)
    assert context["role"] == "member"


def test_expired_jwt_is_401(client, settings) -> None:
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "space_id": str(uuid4()),
            "role": "member",
            "exp": datetime.now(UTC) - timedelta(seconds=1),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    response = client.get(
        "/api/v1/example/ping",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_expired"


def test_health_is_exempt_but_business_route_is_not(client) -> None:
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/_meta/modules").status_code == 200
    assert client.get("/api/v1/example/ping").status_code == 401


def test_health_is_degraded_when_db_ping_fails(client, app) -> None:
    class BrokenDb:
        async def ping(self) -> bool:
            raise RuntimeError("db down")

    original = app.state.db
    app.state.db = BrokenDb()
    try:
        response = client.get("/api/v1/health")
    finally:
        app.state.db = original
    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["db"] == "unavailable"


def test_app_error_is_enveloped(app) -> None:
    @app.get("/raise-not-found")
    async def raise_not_found() -> None:
        raise NotFound("thing_missing", "找不到")

    with TestClient(app) as test_client:
        response = test_client.get("/raise-not-found")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "thing_missing"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-Id"]


def test_unhandled_exception_has_no_stack_or_secret(app) -> None:
    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("super-secret-detail")

    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.get("/boom")
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["details"] is None
    assert response.headers["X-Request-Id"] == body["error"]["request_id"]
    assert "super-secret-detail" not in response.text
    assert "Traceback" not in response.text