"""登录限流 + 注册闸门的黑盒测试（不 import 其他业务模块）。

覆盖：
* 邮箱维度：连续 5 次错密码 → 第 6 次 429（``code=too_many_attempts``、
  ``details.retry_after > 0``、响应头带 ``Retry-After``），且锁定窗口内
  **正确密码同样 429**；
* 成功登录清零：4 次失败 + 1 次成功 + 4 次失败仍不锁，第 5 次再失败才锁；
* 不存在的邮箱同样计数（防枚举：第 6 次也是 429）；
* 阈值来自 ``ConfigRegistry`` 的 ``auth`` 段（``login_max_failures=2`` → 第 3 次锁）；
* IP 维度独立计数（``ip_max_failures=3`` → 第 4 次 429）；
* 注册闸门：``registration_enabled`` / ``require_admin_activation``；
* 未激活账号的**正确密码**不计入邮箱失败计数（``__inactive__:`` 前缀），
  激活后可以正常登录。

限流状态是进程级单例，所以每个用例前后都必须 ``login_throttle.reset()``。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.identity.models import User
from app.modules.identity.throttle import login_throttle

PASSWORD = "CorrectHorse!42"
WRONG_PASSWORD = "WrongPassword!42"
BASE = "/api/v1/identity"


# --------------------------------------------------------------------- helpers


def _register(
    client: TestClient,
    email: str,
    password: str = PASSWORD,
    display_name: str | None = None,
):
    return client.post(
        f"{BASE}/auth/register",
        json={"email": email, "password": password, "display_name": display_name},
    )


def _login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post(
        f"{BASE}/auth/login", json={"email": email, "password": password}
    )


def _error(response) -> str:  # noqa: ANN001
    return response.json()["error"]["code"]


def _details(response) -> dict:  # noqa: ANN001
    return response.json()["error"]["details"] or {}


def _activate(app, email: str) -> None:  # noqa: ANN001
    async def _do() -> None:
        async with app.state.db.session() as session:
            user = await session.scalar(select(User).where(User.email == email))
            assert user is not None
            user.is_active = True

    asyncio.run(_do())


def _active_user(client: TestClient, app, email: str) -> str:  # noqa: ANN001
    response = _register(client, email)
    assert response.status_code == 201, response.text
    _activate(app, email)
    return email


@pytest.fixture(autouse=True)
def _reset_throttle():
    """限流是进程级单例：每个用例前后清空，避免用例互相污染。"""

    login_throttle.reset()
    try:
        yield
    finally:
        login_throttle.reset()


# ------------------------------------------------------------------ 邮箱维度


def test_five_failures_lock_email_and_correct_password_is_also_429(client, app) -> None:
    _active_user(client, app, "locked@example.com")

    for attempt in range(1, 6):
        response = _login(client, "locked@example.com", WRONG_PASSWORD)
        assert response.status_code == 401, f"第 {attempt} 次失败: {response.text}"
        assert _error(response) == "invalid_credentials"

    # 第 6 次：check() 在校验密码之前就拒绝，返回 429 + Retry-After。
    locked = _login(client, "locked@example.com", WRONG_PASSWORD)
    assert locked.status_code == 429, locked.text
    assert _error(locked) == "too_many_attempts"
    assert _details(locked)["retry_after"] > 0
    assert int(locked.headers["retry-after"]) > 0

    # 锁定窗口内即使密码正确也必须 429（否则锁定形同虚设）。
    correct = _login(client, "locked@example.com", PASSWORD)
    assert correct.status_code == 429, correct.text
    assert _error(correct) == "too_many_attempts"
    assert _details(correct)["retry_after"] > 0
    assert int(correct.headers["retry-after"]) > 0


def test_successful_login_resets_failure_counter(client, app) -> None:
    _active_user(client, app, "reset@example.com")

    for _ in range(4):
        assert _login(client, "reset@example.com", WRONG_PASSWORD).status_code == 401

    ok = _login(client, "reset@example.com")
    assert ok.status_code == 200, ok.text

    # 清零后重新累计：再 4 次失败仍未触顶。
    for _ in range(4):
        response = _login(client, "reset@example.com", WRONG_PASSWORD)
        assert response.status_code == 401, response.text
        assert _error(response) == "invalid_credentials"

    # 第 5 次失败才进入锁定（本次请求本身仍是 401，下一次才 429）。
    fifth = _login(client, "reset@example.com", WRONG_PASSWORD)
    assert fifth.status_code == 401, fifth.text

    locked = _login(client, "reset@example.com", PASSWORD)
    assert locked.status_code == 429, locked.text
    assert _error(locked) == "too_many_attempts"


def test_unknown_email_is_counted_the_same_way(client) -> None:
    """不存在的邮箱同样计数，否则 429 时机会暴露「这个邮箱存在」。"""

    for attempt in range(1, 6):
        response = _login(client, "ghost@example.com", WRONG_PASSWORD)
        assert response.status_code == 401, f"第 {attempt} 次: {response.text}"
        assert _error(response) == "invalid_credentials"

    locked = _login(client, "ghost@example.com", WRONG_PASSWORD)
    assert locked.status_code == 429, locked.text
    assert _error(locked) == "too_many_attempts"
    assert _details(locked)["retry_after"] > 0
    assert int(locked.headers["retry-after"]) > 0


# ------------------------------------------------------------------ 阈值配置


def test_login_max_failures_comes_from_config(client, app) -> None:
    _active_user(client, app, "cfg@example.com")
    config = app.state.config
    config.set_override(None, "auth", {"login_max_failures": 2})
    try:
        assert login_throttle.thresholds(config, None)["login_max_failures"] == 2

        for _ in range(2):
            assert (
                _login(client, "cfg@example.com", WRONG_PASSWORD).status_code == 401
            )

        locked = _login(client, "cfg@example.com", WRONG_PASSWORD)
        assert locked.status_code == 429, locked.text
        assert _error(locked) == "too_many_attempts"
    finally:
        config.clear_override(None, "auth")

    # 覆盖撤销后回到 defaults.json 的默认值（5）。
    assert login_throttle.thresholds(config, None)["login_max_failures"] == 5
    assert config.get(None, "auth")["login_max_failures"] == 5


def test_ip_max_failures_is_enforced_independently(client, app) -> None:
    """同一 TestClient 的 IP 固定，3 次失败后第 4 次就被 IP 维度拦下。"""

    app.state.config.set_override(None, "auth", {"ip_max_failures": 3})
    try:
        for index in range(3):
            response = _login(client, f"ip{index}@example.com", WRONG_PASSWORD)
            assert response.status_code == 401, response.text

        blocked = _login(client, "ip3@example.com", WRONG_PASSWORD)
        assert blocked.status_code == 429, blocked.text
        assert _error(blocked) == "too_many_attempts"
        assert _details(blocked)["retry_after"] > 0
        assert int(blocked.headers["retry-after"]) > 0
    finally:
        app.state.config.clear_override(None, "auth")


# ------------------------------------------------------------------ 注册闸门


def test_registration_can_be_disabled_by_config(client, app) -> None:
    app.state.config.set_override(None, "auth", {"registration_enabled": False})
    try:
        response = _register(client, "closed@example.com")
        assert response.status_code == 403, response.text
        assert _error(response) == "registration_disabled"
    finally:
        app.state.config.clear_override(None, "auth")

    allowed = _register(client, "closed@example.com")
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["is_active"] is False


def test_registration_is_inactive_by_default(client) -> None:
    response = _register(client, "waiting@example.com")
    assert response.status_code == 201, response.text
    assert response.json()["is_active"] is False

    denied = _login(client, "waiting@example.com")
    assert denied.status_code == 403, denied.text
    assert _error(denied) == "account_inactive"


def test_registration_auto_activates_when_admin_activation_not_required(
    client, app
) -> None:
    app.state.config.set_override(None, "auth", {"require_admin_activation": False})
    try:
        response = _register(client, "auto@example.com")
        assert response.status_code == 201, response.text
        assert response.json()["is_active"] is True

        ok = _login(client, "auto@example.com")
        assert ok.status_code == 200, ok.text
        assert ok.json()["access_token"] and ok.json()["refresh_token"]
    finally:
        app.state.config.clear_override(None, "auth")

    # 覆盖撤销后回到默认 true：新注册用户必须重新等待管理员激活。
    assert app.state.config.get(None, "auth")["require_admin_activation"] is True


# ------------------------------------------------------------- 未激活账号


def test_inactive_user_correct_password_never_locks_email(client, app) -> None:
    """未激活时正确密码只返回 403（不计邮箱失败），激活后可登录。"""

    _register(client, "sleepy@example.com")

    for attempt in range(1, 7):
        response = _login(client, "sleepy@example.com", PASSWORD)
        assert response.status_code == 403, f"第 {attempt} 次: {response.text}"
        assert _error(response) == "account_inactive"

    _activate(app, "sleepy@example.com")

    ok = _login(client, "sleepy@example.com", PASSWORD)
    assert ok.status_code == 200, ok.text
    assert ok.json()["token_type"] == "bearer"