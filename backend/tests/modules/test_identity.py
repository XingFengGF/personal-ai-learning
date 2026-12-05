"""identity 模块的黑盒 + 服务层测试（独立可跑，不 import 其他业务模块）。

覆盖：注册/激活/登录/refresh 轮换/me/space 创建/成员邀请与退出/权限码/
JWT 注入/ensure_member 角色校验/启动期与运行时配置同步/密码不外泄。

身份来源约定：``/api/v1/identity/**`` 由内核放行空格守卫，模块内部自行校验；
普通业务路由（``/api/v1/example/ping``）仍必须带 space。
"""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import Forbidden
from app.modules.identity.contracts import IdentityService
from app.modules.identity.models import Space, SpaceMembership, User
from app.modules.identity.service import SqlIdentityService

PASSWORD = "CorrectHorse!42"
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


def _run(coro):  # noqa: ANN001
    return asyncio.run(coro)


def _activate(app, email: str, *, admin: bool = False) -> None:
    async def _do() -> None:
        async with app.state.db.session() as session:
            user = await session.scalar(select(User).where(User.email == email))
            assert user is not None
            user.is_active = True
            if admin:
                user.platform_role = "admin"

    _run(_do())


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _stage_tag_and_scale(app) -> tuple[str, float]:
    """从配置里取一个学段与它的 interval_scale，测试里不写死学段字面量。"""

    profiles = app.state.config.get(None, "stage_profiles")
    for tag, profile in profiles.items():
        scale = (profile.get("scheduler") or {}).get("interval_scale")
        if isinstance(scale, (int, float)):
            return tag, float(scale)
    raise AssertionError("stage_profiles.scheduler.interval_scale 缺失")


def _create_active_user(client: TestClient, app, email: str, *, admin: bool = False) -> str:
    response = _register(client, email)
    assert response.status_code == 201, response.text
    _activate(app, email, admin=admin)
    return email


def _login_access(client: TestClient, email: str) -> str:
    response = _login(client, email)
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _logout(client: TestClient, refresh_token: str):
    return client.post(f"{BASE}/auth/logout", json={"refresh_token": refresh_token})


def _new_space(client: TestClient, app, token: str, name: str = "我的空间") -> dict[str, Any]:
    tag, _scale = _stage_tag_and_scale(app)
    response = client.post(
        f"{BASE}/spaces",
        json={"name": name, "stage_tag": tag, "kind": "individual"},
        headers=_bearer(token),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _switch_to(client: TestClient, token: str, space_id: str) -> str:
    response = client.post(
        f"{BASE}/auth/switch-space",
        json={"space_id": space_id},
        headers=_bearer(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _user_id(app, email: str) -> UUID:
    async def _do() -> UUID:
        async with app.state.db.session() as session:
            user = await session.scalar(select(User).where(User.email == email))
            assert user is not None
            return user.id

    return _run(_do())


def _membership_status(app, space_id: UUID, user_id: UUID) -> str | None:
    async def _do() -> str | None:
        async with app.state.db.session() as session:
            row = await session.get(SpaceMembership, (space_id, user_id))
            return None if row is None else row.status

    return _run(_do())


def _error_code(response) -> str:  # noqa: ANN001
    body = response.json()
    return body["error"]["code"]


# ------------------------------------------------------------------ 注册/登录


def test_register_creates_inactive_user_and_leaks_no_password(client) -> None:
    response = _register(client, "alice@example.com", display_name="Alice")
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {
        "user_id",
        "email",
        "display_name",
        "is_active",
        "platform_role",
    }
    assert body["is_active"] is False
    assert body["platform_role"] == "student"
    assert "password" not in response.text.lower()
    assert PASSWORD not in response.text


def test_duplicate_registration_is_conflict(client) -> None:
    assert _register(client, "dup@example.com").status_code == 201
    duplicate = _register(client, "DUP@example.com")
    assert duplicate.status_code == 409
    assert _error_code(duplicate) == "email_taken"


def test_login_before_activation_403_then_admin_activation_allows_login(
    client, app
) -> None:
    _register(client, "bob@example.com")
    denied = _login(client, "bob@example.com")
    assert denied.status_code == 403
    assert _error_code(denied) == "account_inactive"

    _activate(app, "bob@example.com")

    ok = _login(client, "bob@example.com")
    assert ok.status_code == 200, ok.text
    tokens = ok.json()
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == 15 * 60
    assert tokens["access_token"] and tokens["refresh_token"]


def test_wrong_password_and_unknown_email_share_the_same_401(client, app) -> None:
    _create_active_user(client, app, "carol@example.com")
    wrong = _login(client, "carol@example.com", password="WrongPassword!1")
    unknown = _login(client, "nobody@example.com", password="WrongPassword!1")
    assert wrong.status_code == unknown.status_code == 401
    assert _error_code(wrong) == _error_code(unknown) == "invalid_credentials"
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_weak_password_is_422(client) -> None:
    response = _register(client, "short@example.com", password="short")
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "weak_password"
    assert "至少" in body["message"]


# --------------------------------------------------------------------- tokens


def test_refresh_rotates_and_old_refresh_is_rejected(client, app) -> None:
    _create_active_user(client, app, "rotate@example.com")
    tokens = _login(client, "rotate@example.com").json()
    old_refresh = tokens["refresh_token"]

    first = client.post(f"{BASE}/auth/refresh", json={"refresh_token": old_refresh})
    assert first.status_code == 200, first.text
    rotated = first.json()
    assert rotated["refresh_token"] != old_refresh
    assert rotated["access_token"] != tokens["access_token"]

    replay = client.post(f"{BASE}/auth/refresh", json={"refresh_token": old_refresh})
    assert replay.status_code == 401
    assert _error_code(replay) == "invalid_refresh_token"

    second = client.post(
        f"{BASE}/auth/refresh", json={"refresh_token": rotated["refresh_token"]}
    )
    assert second.status_code == 200


def test_invalid_refresh_is_401(client) -> None:
    response = client.post(
        f"{BASE}/auth/refresh", json={"refresh_token": "not-a-real-token"}
    )
    assert response.status_code == 401
    assert _error_code(response) == "invalid_token"


def test_refresh_token_cannot_be_used_as_bearer_access_token(client, app, settings) -> None:
    _create_active_user(client, app, "typer@example.com")
    token = _login_access(client, "typer@example.com")
    space = _new_space(client, app, token)
    switched = client.post(
        f"{BASE}/auth/switch-space",
        json={"space_id": space["space_id"]},
        headers=_bearer(token),
    ).json()

    refresh_token = switched["refresh_token"]
    payload = jwt.decode(
        refresh_token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
    )
    # refresh 不携带 space（否则内核 decoder 会把它当 7 天有效的 access 用）。
    assert payload["type"] == "refresh"
    assert payload["space_id"] is None
    assert payload["role"] == "member"

    denied = client.get(
        f"{BASE}/spaces/{space['space_id']}", headers=_bearer(refresh_token)
    )
    assert denied.status_code == 401
    assert _error_code(denied) == "invalid_token_type"


def test_switched_token_carries_space_claim(client, app, settings) -> None:
    _create_active_user(client, app, "jwt@example.com")
    token = _login_access(client, "jwt@example.com")
    space = _new_space(client, app, token, name="JWT 空间")

    switched = _switch_to(client, token, space["space_id"])
    payload = jwt.decode(
        switched, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
    )
    assert payload["space_id"] == space["space_id"]
    assert payload["role"] == "owner"
    assert payload["type"] == "access"
    assert payload["user_id"] == str(_user_id(app, "jwt@example.com"))

    detail = client.get(f"{BASE}/spaces/{space['space_id']}", headers=_bearer(switched))
    assert detail.status_code == 200
    assert detail.json()["space_id"] == space["space_id"]


def test_login_token_has_no_space_but_me_works(client, app) -> None:
    _create_active_user(client, app, "me@example.com")
    token = _login_access(client, "me@example.com")

    me = client.get(f"{BASE}/auth/me", headers=_bearer(token))
    assert me.status_code == 200, me.text
    body = me.json()
    assert body["user"]["email"] == "me@example.com"
    assert body["spaces"] == []
    assert body["current_space_id"] is None

    space = _new_space(client, app, token, name="第二个家")
    switched = _switch_to(client, token, space["space_id"])
    me_after = client.get(f"{BASE}/auth/me", headers=_bearer(switched)).json()
    assert me_after["current_space_id"] == space["space_id"]
    assert [item["space"]["space_id"] for item in me_after["spaces"]] == [
        space["space_id"]
    ]
    assert me_after["spaces"][0]["role"] == "owner"


# --------------------------------------------------------------------- logout


def test_logout_revokes_refresh_token(client, app) -> None:
    """登出后同一枚 refresh 不能再续期（服务端已置 revoked_at）。"""

    _create_active_user(client, app, "logout1@example.com")
    refresh_token = _login(client, "logout1@example.com").json()["refresh_token"]

    response = _logout(client, refresh_token)
    assert response.status_code == 204, response.text
    assert response.content == b""

    refreshed = client.post(
        f"{BASE}/auth/refresh", json={"refresh_token": refresh_token}
    )
    assert refreshed.status_code == 401
    assert _error_code(refreshed) == "invalid_refresh_token"


def test_logout_is_idempotent(client, app) -> None:
    """同一枚 refresh 重复登出仍然 204：已撤销当作已登出，不报错。"""

    _create_active_user(client, app, "logout2@example.com")
    refresh_token = _login(client, "logout2@example.com").json()["refresh_token"]

    assert _logout(client, refresh_token).status_code == 204
    again = _logout(client, refresh_token)
    assert again.status_code == 204, again.text
    assert again.content == b""

    # 幂等不等于「又撤了一次」：refresh 仍然不可用。
    refreshed = client.post(
        f"{BASE}/auth/refresh", json={"refresh_token": refresh_token}
    )
    assert refreshed.status_code == 401


def test_logout_with_invalid_refresh_token_is_204(client, app) -> None:
    """非法 refresh 也 204：登出永远成功，且不泄漏 token 是否有效。"""

    response = _logout(client, "garbage")
    assert response.status_code == 204, response.text
    assert response.content == b""

    # 与「真实已撤销 refresh」的响应完全一致，无法据此区分 token 真伪。
    _create_active_user(client, app, "logout3@example.com")
    real = _login(client, "logout3@example.com").json()["refresh_token"]
    assert _logout(client, real).status_code == 204
    assert _logout(client, real).status_code == 204

    # 空 refresh 由 pydantic 拦成 422（契约要求 min_length=1），不是 401。
    assert client.post(f"{BASE}/auth/logout", json={"refresh_token": ""}).status_code == 422


def test_access_token_survives_logout_by_design(client, app) -> None:
    """设计取舍：登出不撤销 access，15 分钟内旧 access 仍能访问 /auth/me。

    无状态 JWT 没有吊销表；若为登出逐请求查库，鉴权就不再无状态。
    前端登出后立即丢弃 access，窗口内残留风险由 15 分钟 TTL 兜底。
    """

    _create_active_user(client, app, "logout4@example.com")
    tokens = _login(client, "logout4@example.com").json()

    assert _logout(client, tokens["refresh_token"]).status_code == 204

    # refresh 已死，access 仍活 —— 这就是「不撤销 access」的可见后果。
    assert (
        client.post(
            f"{BASE}/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 401
    )
    me = client.get(f"{BASE}/auth/me", headers=_bearer(tokens["access_token"]))
    assert me.status_code == 200, me.text
    assert me.json()["user"]["email"] == "logout4@example.com"


# --------------------------------------------------------------------- spaces


def test_create_space_makes_creator_owner_member(client, app) -> None:
    _create_active_user(client, app, "owner1@example.com")
    token = _login_access(client, "owner1@example.com")
    space = _new_space(client, app, token)

    switched = _switch_to(client, token, space["space_id"])
    members = client.get(
        f"{BASE}/spaces/{space['space_id']}/members", headers=_bearer(switched)
    )
    assert members.status_code == 200, members.text
    rows = members.json()
    assert len(rows) == 1
    assert rows[0]["role"] == "owner"
    assert rows[0]["status"] == "active"
    assert rows[0]["email"] == "owner1@example.com"

    listed = client.get(f"{BASE}/spaces", headers=_bearer(switched)).json()
    assert [(item["space"]["space_id"], item["role"]) for item in listed] == [
        (space["space_id"], "owner")
    ]


def test_non_member_cannot_read_space(client, app) -> None:
    _create_active_user(client, app, "owner2@example.com")
    owner_token = _login_access(client, "owner2@example.com")
    space = _new_space(client, app, owner_token, name="私有空间")

    _create_active_user(client, app, "outsider@example.com")
    outsider_token = _login_access(client, "outsider@example.com")
    response = client.get(
        f"{BASE}/spaces/{space['space_id']}", headers=_bearer(outsider_token)
    )
    assert response.status_code == 403
    assert _error_code(response) == "not_a_member"

    listing = client.get(f"{BASE}/spaces", headers=_bearer(outsider_token)).json()
    assert listing == []


def test_switch_space_to_foreign_space_is_403(client, app) -> None:
    _create_active_user(client, app, "owner3@example.com")
    owner_token = _login_access(client, "owner3@example.com")
    space = _new_space(client, app, owner_token)

    _create_active_user(client, app, "wanderer@example.com")
    wanderer_token = _login_access(client, "wanderer@example.com")
    response = client.post(
        f"{BASE}/auth/switch-space",
        json={"space_id": space["space_id"]},
        headers=_bearer(wanderer_token),
    )
    assert response.status_code == 403
    assert _error_code(response) == "not_a_member"


def test_owner_can_patch_space_and_other_member_cannot(client, app) -> None:
    _create_active_user(client, app, "patch_owner@example.com")
    owner_token = _login_access(client, "patch_owner@example.com")
    space = _new_space(client, app, owner_token)
    owner_switched = _switch_to(client, owner_token, space["space_id"])

    patched = client.patch(
        f"{BASE}/spaces/{space['space_id']}",
        json={"name": "改名后的空间"},
        headers=_bearer(owner_switched),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "改名后的空间"

    # 老师身份不能用 PATCH（只有 owner/admin）。
    _create_active_user(client, app, "patch_teacher@example.com")
    teacher_token = _login_access(client, "patch_teacher@example.com")
    invitation = client.post(
        f"{BASE}/spaces/{space['space_id']}/invite",
        json={"email": "patch_teacher@example.com", "role": "teacher"},
        headers=_bearer(owner_switched),
    ).json()
    accepted = client.post(
        f"{BASE}/invitations/accept",
        json={"token": invitation["token"]},
        headers=_bearer(teacher_token),
    )
    assert accepted.status_code == 200, accepted.text
    teacher_switched = _switch_to(client, teacher_token, space["space_id"])

    forbidden = client.patch(
        f"{BASE}/spaces/{space['space_id']}",
        json={"name": "老师改的名字"},
        headers=_bearer(teacher_switched),
    )
    assert forbidden.status_code == 403
    assert _error_code(forbidden) == "role_forbidden"


def test_space_settings_sync_all_json_sections_into_config_registry(client, app) -> None:
    """dict 段深合并、标量/列表段整体替换，全部进 ConfigRegistry。"""

    _create_active_user(client, app, "cfg@example.com")
    token = _login_access(client, "cfg@example.com")
    config = app.state.config

    created = client.post(
        f"{BASE}/spaces",
        json={
            "name": "配置空间",
            "stage_tag": "high",
            "kind": "individual",
            "settings": {
                "question_types": ["choice"],
                "stage_tag": "high",
                "scheduler": {"interval_scale": 1.1},
            },
        },
        headers=_bearer(token),
    )
    assert created.status_code == 201, created.text
    space_id = created.json()["space_id"]

    # 标量与列表段：整体替换
    assert config.get(space_id, "question_types") == ["choice"]
    assert config.get(space_id, "stage_tag") == "high"
    # dict 段：深合并，覆盖 interval_scale 但保留其它默认值
    scheduler = config.get(space_id, "scheduler")
    assert scheduler["interval_scale"] == pytest.approx(1.1)
    assert scheduler["intervals_days"] == [1, 3, 7, 14, 30, 60]
    assert scheduler["half_life_days"] == 45
    # 学段 profile 带来的其它段也在
    assert config.get(space_id, "tutor")

    # stage_profiles 里的 ``_note`` 是内部占位键，显式过滤，不进 ConfigRegistry
    assert config.get(space_id, "_note") == {}

    # PATCH 后继续同步（列表整体替换，未改的 dict 覆盖保持）
    switched = _switch_to(client, token, space_id)
    patched = client.patch(
        f"{BASE}/spaces/{space_id}",
        json={"settings": {"question_types": ["choice", "proof"]}},
        headers=_bearer(switched),
    )
    assert patched.status_code == 200, patched.text
    assert config.get(space_id, "question_types") == ["choice", "proof"]
    assert config.get(space_id, "scheduler")["interval_scale"] == pytest.approx(1.1)


def test_space_settings_are_isolated_per_space(client, app) -> None:
    """跨 space 隔离：一个空间的覆盖不能污染另一个空间。"""

    _create_active_user(client, app, "cfg2@example.com")
    token = _login_access(client, "cfg2@example.com")
    config = app.state.config

    first = client.post(
        f"{BASE}/spaces",
        json={
            "name": "空间一",
            "stage_tag": "high",
            "kind": "individual",
            "settings": {
                "question_types": ["choice"],
                "stage_tag": "high",
                "scheduler": {"interval_scale": 1.1},
            },
        },
        headers=_bearer(token),
    )
    second = client.post(
        f"{BASE}/spaces",
        json={
            "name": "空间二",
            "stage_tag": "college",
            "kind": "individual",
            "settings": {
                "question_types": ["essay"],
                "stage_tag": "college",
                "scheduler": {"interval_scale": 0.33},
            },
        },
        headers=_bearer(token),
    )
    assert first.status_code == second.status_code == 201
    first_id, second_id = first.json()["space_id"], second.json()["space_id"]

    assert config.get(first_id, "question_types") == ["choice"]
    assert config.get(second_id, "question_types") == ["essay"]
    assert config.get(first_id, "stage_tag") == "high"
    assert config.get(second_id, "stage_tag") == "college"
    assert config.get(first_id, "scheduler")["interval_scale"] == pytest.approx(1.1)
    assert config.get(second_id, "scheduler")["interval_scale"] == pytest.approx(0.33)
    # 未覆盖 scheduler 的空间仍然使用全局默认值
    assert config.get(None, "scheduler")["interval_scale"] != 1.1


def test_every_configured_stage_profile_is_applied(client, app) -> None:
    """defaults.json 新增学段（如 vocational/adult）自动生效，代码无学段字面量。"""

    profiles = app.state.config.get(None, "stage_profiles")
    assert profiles, "stage_profiles 配置缺失"
    _create_active_user(client, app, "stages@example.com")
    token = _login_access(client, "stages@example.com")
    config = app.state.config

    checked = 0
    for tag, profile in profiles.items():
        expected = (profile.get("scheduler") or {}).get("interval_scale")
        if expected is None:
            continue
        created = client.post(
            f"{BASE}/spaces",
            json={"name": f"space-{tag}", "stage_tag": tag, "kind": "individual"},
            headers=_bearer(token),
        )
        assert created.status_code == 201, created.text
        space_id = created.json()["space_id"]
        assert config.get(space_id, "stage_tag") == tag
        assert config.get(space_id, "scheduler")["interval_scale"] == pytest.approx(
            float(expected)
        )
        checked += 1
    assert checked >= 2, "至少应校验两个已配置学段"

    # 未配置 profile 的标签仍可建 space（回落默认 profile），但 stage_tag 保持自身值。
    fallback = client.post(
        f"{BASE}/spaces",
        json={"name": "混合学段空间", "stage_tag": "mixed", "kind": "mixed"},
        headers=_bearer(token),
    )
    assert fallback.status_code == 201, fallback.text
    fallback_id = fallback.json()["space_id"]
    assert config.get(fallback_id, "stage_tag") == "mixed"
    assert config.get(fallback_id, "scheduler")


# ------------------------------------------------------------------- members


def test_invite_accept_and_member_list(client, app) -> None:
    _create_active_user(client, app, "boss@example.com")
    boss_token = _login_access(client, "boss@example.com")
    space = _new_space(client, app, boss_token, name="班级空间")
    boss_switched = _switch_to(client, boss_token, space["space_id"])

    _create_active_user(client, app, "student1@example.com")
    student_token = _login_access(client, "student1@example.com")

    invitation = client.post(
        f"{BASE}/spaces/{space['space_id']}/invite",
        json={"email": "student1@example.com", "role": "student"},
        headers=_bearer(boss_switched),
    )
    assert invitation.status_code == 201, invitation.text
    payload = invitation.json()
    assert payload["email"] == "student1@example.com"
    assert payload["role"] == "student"

    accepted = client.post(
        f"{BASE}/invitations/accept",
        json={"token": payload["token"]},
        headers=_bearer(student_token),
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["role"] == "student"
    assert accepted.json()["status"] == "active"

    members = client.get(
        f"{BASE}/spaces/{space['space_id']}/members", headers=_bearer(boss_switched)
    ).json()
    assert sorted(row["email"] for row in members) == [
        "boss@example.com",
        "student1@example.com",
    ]


def test_invitation_token_is_single_use_and_email_bound(client, app) -> None:
    _create_active_user(client, app, "inviter@example.com")
    inviter_token = _login_access(client, "inviter@example.com")
    space = _new_space(client, app, inviter_token)
    inviter_switched = _switch_to(client, inviter_token, space["space_id"])

    _create_active_user(client, app, "wanted@example.com")
    _create_active_user(client, app, "wrong@example.com")
    token = client.post(
        f"{BASE}/spaces/{space['space_id']}/invite",
        json={"email": "wanted@example.com", "role": "student"},
        headers=_bearer(inviter_switched),
    ).json()["token"]

    wrong_token = _login_access(client, "wrong@example.com")
    mismatch = client.post(
        f"{BASE}/invitations/accept",
        json={"token": token},
        headers=_bearer(wrong_token),
    )
    assert mismatch.status_code == 403
    assert _error_code(mismatch) == "invite_email_mismatch"

    wanted_token = _login_access(client, "wanted@example.com")
    ok = client.post(
        f"{BASE}/invitations/accept",
        json={"token": token},
        headers=_bearer(wanted_token),
    )
    assert ok.status_code == 200, ok.text

    replay = client.post(
        f"{BASE}/invitations/accept",
        json={"token": token},
        headers=_bearer(wanted_token),
    )
    assert replay.status_code == 404
    assert _error_code(replay) == "invitation_not_found"


def test_student_cannot_invite(client, app) -> None:
    _create_active_user(client, app, "owner4@example.com")
    owner_token = _login_access(client, "owner4@example.com")
    space = _new_space(client, app, owner_token)
    owner_switched = _switch_to(client, owner_token, space["space_id"])

    _create_active_user(client, app, "student2@example.com")
    student_token = _login_access(client, "student2@example.com")
    token = client.post(
        f"{BASE}/spaces/{space['space_id']}/invite",
        json={"email": "student2@example.com", "role": "student"},
        headers=_bearer(owner_switched),
    ).json()["token"]
    client.post(
        f"{BASE}/invitations/accept",
        json={"token": token},
        headers=_bearer(student_token),
    )
    student_switched = _switch_to(client, student_token, space["space_id"])

    response = client.post(
        f"{BASE}/spaces/{space['space_id']}/invite",
        json={"email": "someone@example.com", "role": "student"},
        headers=_bearer(student_switched),
    )
    assert response.status_code == 403
    assert _error_code(response) == "role_forbidden"


def test_member_leave_keeps_status_left_and_blocks_access(client, app) -> None:
    _create_active_user(client, app, "owner5@example.com")
    owner_token = _login_access(client, "owner5@example.com")
    space = _new_space(client, app, owner_token)
    owner_switched = _switch_to(client, owner_token, space["space_id"])

    _create_active_user(client, app, "leaver@example.com")
    leaver_token = _login_access(client, "leaver@example.com")
    invite_token = client.post(
        f"{BASE}/spaces/{space['space_id']}/invite",
        json={"email": "leaver@example.com", "role": "student"},
        headers=_bearer(owner_switched),
    ).json()["token"]
    client.post(
        f"{BASE}/invitations/accept",
        json={"token": invite_token},
        headers=_bearer(leaver_token),
    )
    leaver_switched = _switch_to(client, leaver_token, space["space_id"])
    leaver_id = _user_id(app, "leaver@example.com")

    left = client.delete(
        f"{BASE}/spaces/{space['space_id']}/members/{leaver_id}",
        headers=_bearer(leaver_switched),
    )
    assert left.status_code == 204, left.text

    assert _membership_status(app, UUID(space["space_id"]), leaver_id) == "left"

    blocked = client.get(
        f"{BASE}/spaces/{space['space_id']}", headers=_bearer(leaver_switched)
    )
    assert blocked.status_code == 403
    assert _error_code(blocked) == "not_a_member"

    # 个人账号与 membership 行都还在（不级联删除个人数据）。
    async def _still_there() -> bool:
        async with app.state.db.session() as session:
            user = await session.get(User, leaver_id)
            membership = await session.get(
                SpaceMembership, (UUID(space["space_id"]), leaver_id)
            )
            return user is not None and membership is not None

    assert _run(_still_there()) is True

    # 退出后重新接受邀请可以恢复成员资格。
    reinvite = client.post(
        f"{BASE}/spaces/{space['space_id']}/invite",
        json={"email": "leaver@example.com", "role": "student"},
        headers=_bearer(owner_switched),
    )
    assert reinvite.status_code == 201, reinvite.text


def test_owner_cannot_leave_own_space(client, app) -> None:
    _create_active_user(client, app, "sticky@example.com")
    token = _login_access(client, "sticky@example.com")
    space = _new_space(client, app, token)
    switched = _switch_to(client, token, space["space_id"])
    owner_id = _user_id(app, "sticky@example.com")

    response = client.delete(
        f"{BASE}/spaces/{space['space_id']}/members/{owner_id}",
        headers=_bearer(switched),
    )
    assert response.status_code == 403
    assert _error_code(response) == "owner_cannot_leave"


# --------------------------------------------------------------------- admin


def test_admin_endpoints_require_platform_admin(client, app) -> None:
    _create_active_user(client, app, "plain@example.com")
    plain_token = _login_access(client, "plain@example.com")
    denied = client.get(f"{BASE}/admin/users", headers=_bearer(plain_token))
    assert denied.status_code == 403
    assert _error_code(denied) == "admin_required"

    _create_active_user(client, app, "root@example.com", admin=True)
    admin_token = _login_access(client, "root@example.com")
    ok = client.get(f"{BASE}/admin/users", headers=_bearer(admin_token))
    assert ok.status_code == 200, ok.text
    emails = {row["email"] for row in ok.json()}
    assert {"plain@example.com", "root@example.com"} <= emails
    assert "password" not in ok.text.lower()


def test_admin_activate_and_deactivate_via_api(client, app) -> None:
    _create_active_user(client, app, "root2@example.com", admin=True)
    admin_token = _login_access(client, "root2@example.com")
    _register(client, "pending@example.com")
    pending_id = _user_id(app, "pending@example.com")

    activated = client.post(
        f"{BASE}/admin/users/{pending_id}/activate", headers=_bearer(admin_token)
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["is_active"] is True
    pending_tokens = _login(client, "pending@example.com")
    assert pending_tokens.status_code == 200

    deactivated = client.post(
        f"{BASE}/admin/users/{pending_id}/deactivate", headers=_bearer(admin_token)
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert _login(client, "pending@example.com").status_code == 403

    # 停用同时吊销 refresh，旧 refresh 立刻失效。
    revoked = client.post(
        f"{BASE}/auth/refresh",
        json={"refresh_token": pending_tokens.json()["refresh_token"]},
    )
    assert revoked.status_code == 401
    assert _error_code(revoked) == "invalid_refresh_token"


def test_admin_cannot_deactivate_self(client, app) -> None:
    _create_active_user(client, app, "root3@example.com", admin=True)
    admin_token = _login_access(client, "root3@example.com")
    admin_id = _user_id(app, "root3@example.com")
    response = client.post(
        f"{BASE}/admin/users/{admin_id}/deactivate", headers=_bearer(admin_token)
    )
    assert response.status_code == 403
    assert _error_code(response) == "cannot_deactivate_self"


# ------------------------------------------------------- service / boundary


async def test_ensure_member_role_validation(app) -> None:
    tag, _scale = _stage_tag_and_scale(app)
    service = SqlIdentityService(
        app.state.db, settings=app.state.settings, config=app.state.config
    )

    async with app.state.db.session() as session:
        owner = User(email="svc_owner@example.com", password_hash="x", is_active=True)
        outsider = User(
            email="svc_outsider@example.com", password_hash="x", is_active=True
        )
        session.add_all([owner, outsider])
        await session.flush()
        space = Space(
            name="服务层空间",
            stage_tag=tag,
            kind="individual",
            owner_user_id=owner.id,
            settings={},
        )
        session.add(space)
        await session.flush()
        session.add(
            SpaceMembership(
                space_id=space.id, user_id=owner.id, role="owner", status="active"
            )
        )
        space_id, owner_id, outsider_id = space.id, owner.id, outsider.id

    def ctx_for(user_id: UUID, space: UUID | None = space_id) -> RequestContext:
        return RequestContext(
            user_id=user_id,
            space_id=space,
            role="owner",
            request_id="req-svc",
            trace_id="trace-svc",
        )

    member = await service.ensure_member(ctx_for(owner_id), space_id)
    assert member.role == "owner" and member.status == "active"

    # space_id=None 时取 ctx.space_id
    implicit = await service.ensure_member(ctx_for(owner_id))
    assert implicit.space_id == space_id

    with pytest.raises(Forbidden) as role_exc:
        await service.ensure_member(ctx_for(owner_id), space_id, roles=("teacher",))
    assert role_exc.value.code == "role_forbidden"

    with pytest.raises(Forbidden) as outsider_exc:
        await service.ensure_member(ctx_for(outsider_id), space_id)
    assert outsider_exc.value.code == "not_a_member"

    with pytest.raises(Forbidden) as no_space_exc:
        await service.ensure_member(ctx_for(owner_id, None))
    assert no_space_exc.value.code == "space_required"

    # get_space 也遵守 membership 边界
    with pytest.raises(Forbidden):
        await service.get_space(ctx_for(outsider_id), space_id)


def test_service_is_registered_for_other_modules(client, app) -> None:
    service = app.state.ctx.with_module("planning").get_service(IdentityService)
    assert isinstance(service, IdentityService)
    assert service is app.state.services.get(IdentityService, requester="test")


def test_startup_syncs_all_json_sections_and_isolates_spaces(app, settings) -> None:
    """启动时把库里已有 spaces 的所有 JSON 段灌进新的 ConfigRegistry。"""

    from app.main import create_app

    async def _seed() -> tuple[UUID, UUID]:
        async with app.state.db.session() as session:
            user = User(
                email="seed@example.com", password_hash="x", is_active=True
            )
            session.add(user)
            await session.flush()
            first = Space(
                name="启动同步空间 A",
                stage_tag="high",
                kind="individual",
                owner_user_id=user.id,
                settings={
                    "stage_tag": "high",
                    "question_types": ["choice"],
                    "scheduler": {"interval_scale": 0.42},
                    # 内部占位键：不应进 ConfigRegistry
                    "_note": "internal-only",
                },
            )
            second = Space(
                name="启动同步空间 B",
                stage_tag="college",
                kind="individual",
                owner_user_id=user.id,
                settings={
                    "question_types": ["essay"],
                    "scheduler": {"interval_scale": 0.77},
                },
            )
            session.add_all([first, second])
            await session.flush()
            return first.id, second.id

    first_id, second_id = _run(_seed())

    fresh_app = create_app(settings=settings)
    with TestClient(fresh_app):
        config = fresh_app.state.config
        assert config.get(first_id, "stage_tag") == "high"
        assert config.get(first_id, "question_types") == ["choice"]
        scheduler = config.get(first_id, "scheduler")
        assert scheduler["interval_scale"] == pytest.approx(0.42)
        assert scheduler["half_life_days"] == 45  # 深合并保留默认
        assert config.get(first_id, "_note") == {}

        # 第二个 space 的 stage_tag 由列值补齐，且与第一个空间互不影响
        assert config.get(second_id, "stage_tag") == "college"
        assert config.get(second_id, "question_types") == ["essay"]
        assert config.get(second_id, "scheduler")["interval_scale"] == pytest.approx(
            0.77
        )
        assert config.get(first_id, "question_types") == ["choice"]


def test_business_routes_still_require_space(client) -> None:
    """内核只放行 identity；普通业务路由没有 space 仍然 401。"""

    response = client.get("/api/v1/example/ping")
    assert response.status_code == 401
    assert _error_code(response) == "space_required"


def test_identity_routes_do_not_leak_password_hash_anywhere(client, app) -> None:
    _create_active_user(client, app, "leak@example.com")
    token = _login_access(client, "leak@example.com")
    space = _new_space(client, app, token)
    switched = _switch_to(client, token, space["space_id"])

    bodies = [
        _register(client, "leak2@example.com").text,
        _login(client, "leak@example.com").text,
        client.get(f"{BASE}/auth/me", headers=_bearer(switched)).text,
        client.get(f"{BASE}/spaces", headers=_bearer(switched)).text,
        client.get(
            f"{BASE}/spaces/{space['space_id']}/members", headers=_bearer(switched)
        ).text,
    ]
    for body in bodies:
        assert "password" not in body.lower()
        assert PASSWORD not in body
        assert "bcrypt" not in body.lower()