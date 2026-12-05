"""Read-only API tests: tutor ``/llm/calls`` + platform ``/pii/stats`` / ``kv_backend``.

Every test drives the real ASGI app through ``TestClient`` with the dev auth
headers and seeds the isolated SQLite file directly, so the projection /
aggregation is what gets exercised (not another module's write path). No test
touches the network.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.identity.models import User
from app.modules.ingestion.models import PiiScrubLog, SourceDocument
from app.modules.tutor.models import LLMCallLog

TUTOR_CALLS = "/api/v1/tutor/llm/calls"
PLATFORM_PII_STATS = "/api/v1/platform/pii/stats"
PLATFORM_KILLSWITCH = "/api/v1/platform/killswitch"

#: The complete read model; nothing outside this set may appear in a call row.
CALL_FIELDS = frozenset(
    {
        "created_at",
        "model",
        "provider",
        "task_type",
        "input_tokens",
        "output_tokens",
        "cost_credits",
        "cached",
        "fallback_from",
        "status",
    }
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def headers(
    *,
    role: str = "admin",
    space_id: UUID,
    user_id: UUID | None = None,
) -> dict[str, str]:
    return {
        "X-Role": role,
        "X-Space-Id": str(space_id),
        "X-User-Id": str(user_id or uuid4()),
    }


def run(coro: Any) -> Any:
    """Tiny sync bridge so a sync test can seed rows through the async engine."""

    return asyncio.run(coro)


def insert_calls(app: Any, space_id: UUID, calls: list[dict[str, Any]]) -> None:
    async def _do() -> None:
        async with app.state.db.session() as session:
            for call in calls:
                session.add(LLMCallLog(space_id=space_id, **call))

    run(_do())


def insert_pii_logs(app: Any, space_id: UUID, logs: list[dict[str, Any]]) -> None:
    """Insert the count-only scrub rows plus the FK parent they reference."""

    async def _do() -> None:
        async with app.state.db.session() as session:
            document = SourceDocument(
                id=uuid4(),
                space_id=space_id,
                name="pii-stats.pdf",
                sha256=uuid4().hex,
            )
            session.add(document)
            for entry in logs:
                session.add(
                    PiiScrubLog(
                        space_id=space_id,
                        document_id=document.id,
                        **entry,
                    )
                )

    run(_do())


def call_row(
    *,
    model: str,
    created_at: datetime,
    task_type: str = "tutor_reply",
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "task_type": task_type,
        "model": model,
        "provider": "vendor-x",
        "input_tokens": 100,
        "output_tokens": 40,
        "cost_credits": 0.0012,
        "cached": False,
        "fallback_from": None,
        "status": "ok",
        "created_at": created_at,
    }
    payload.update(overrides)
    return payload


# ---------------------------------------------------------------------------
# GET /api/v1/tutor/llm/calls
# ---------------------------------------------------------------------------
def test_llm_calls_admin_reads_newest_first(client: TestClient, app: Any) -> None:
    space_id = uuid4()
    insert_calls(
        app,
        space_id,
        [
            call_row(model="model-old", created_at=datetime(2026, 3, 1, 8, 0, tzinfo=UTC)),
            call_row(
                model="model-new",
                created_at=datetime(2026, 3, 20, 8, 0, tzinfo=UTC),
                cached=True,
                fallback_from="model-old",
                cost_credits=None,
            ),
        ],
    )

    response = client.get(TUTOR_CALLS, headers=headers(role="admin", space_id=space_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["space_id"] == str(space_id)
    assert body["total"] == 2
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert [item["model"] for item in body["items"]] == ["model-new", "model-old"]
    newest, oldest = body["items"]
    assert set(newest) == CALL_FIELDS
    assert newest["created_at"].startswith("2026-03-20T")
    assert newest["cached"] is True
    assert newest["fallback_from"] == "model-old"
    assert newest["cost_credits"] is None
    assert oldest["cached"] is False
    assert oldest["cost_credits"] == pytest.approx(0.0012)


def test_llm_calls_owner_allowed(client: TestClient, app: Any) -> None:
    space_id = uuid4()
    insert_calls(
        app,
        space_id,
        [call_row(model="model-a", created_at=datetime(2026, 3, 5, 8, 0, tzinfo=UTC))],
    )

    response = client.get(TUTOR_CALLS, headers=headers(role="owner", space_id=space_id))

    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1


def test_llm_calls_member_forbidden(client: TestClient) -> None:
    response = client.get(
        TUTOR_CALLS,
        headers=headers(role="member", space_id=uuid4()),
    )

    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "admin_required"


def test_llm_calls_month_filter(client: TestClient, app: Any) -> None:
    space_id = uuid4()
    insert_calls(
        app,
        space_id,
        [
            call_row(model="m-mar-1", created_at=datetime(2026, 3, 2, 8, 0, tzinfo=UTC)),
            call_row(model="m-mar-2", created_at=datetime(2026, 3, 31, 23, 0, tzinfo=UTC)),
            call_row(model="m-apr", created_at=datetime(2026, 4, 1, 0, 5, tzinfo=UTC)),
        ],
    )

    march = client.get(
        TUTOR_CALLS,
        params={"month": "2026-03"},
        headers=headers(space_id=space_id),
    )
    assert march.status_code == 200, march.text
    body = march.json()
    assert body["month"] == "2026-03"
    assert body["total"] == 2
    assert [item["model"] for item in body["items"]] == ["m-mar-2", "m-mar-1"]

    empty = client.get(
        TUTOR_CALLS,
        params={"month": "2026-05"},
        headers=headers(space_id=space_id),
    )
    assert empty.status_code == 200, empty.text
    assert empty.json()["total"] == 0
    assert empty.json()["items"] == []


def test_llm_calls_invalid_month_is_422(client: TestClient) -> None:
    bad_month = client.get(
        TUTOR_CALLS,
        params={"month": "2026-13"},
        headers=headers(space_id=uuid4()),
    )
    assert bad_month.status_code == 422, bad_month.text
    assert bad_month.json()["error"]["code"] == "invalid_month"

    bad_shape = client.get(
        TUTOR_CALLS,
        params={"month": "2026-3"},
        headers=headers(space_id=uuid4()),
    )
    assert bad_shape.status_code == 422, bad_shape.text


def test_llm_calls_never_exposes_prompt_or_response(
    client: TestClient,
    app: Any,
) -> None:
    space_id = uuid4()
    insert_calls(
        app,
        space_id,
        [
            call_row(
                model="model-a",
                created_at=datetime(2026, 3, 5, 8, 0, tzinfo=UTC),
                status="ok",
            )
        ],
    )

    response = client.get(TUTOR_CALLS, headers=headers(space_id=space_id))

    assert response.status_code == 200, response.text
    payload = response.text
    assert '"prompt"' not in payload
    assert '"response"' not in payload
    assert "prompt" not in payload
    assert "response" not in payload
    assert set(response.json()["items"][0]) == CALL_FIELDS


def test_llm_calls_pagination(client: TestClient, app: Any) -> None:
    space_id = uuid4()
    insert_calls(
        app,
        space_id,
        [
            call_row(model=f"model-{index}", created_at=datetime(2026, 5, index, 8, 0, tzinfo=UTC))
            for index in range(1, 6)
        ],
    )

    response = client.get(
        TUTOR_CALLS,
        params={"limit": 2, "offset": 2},
        headers=headers(space_id=space_id),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 5
    assert body["limit"] == 2
    assert body["offset"] == 2
    assert [item["model"] for item in body["items"]] == ["model-3", "model-2"]

    oversized = client.get(
        TUTOR_CALLS,
        params={"limit": 201},
        headers=headers(space_id=space_id),
    )
    assert oversized.status_code == 422, oversized.text


def test_llm_calls_are_space_scoped(client: TestClient, app: Any) -> None:
    own_space = uuid4()
    other_space = uuid4()
    insert_calls(
        app,
        own_space,
        [call_row(model="own-model", created_at=datetime(2026, 3, 5, 8, 0, tzinfo=UTC))],
    )
    insert_calls(
        app,
        other_space,
        [call_row(model="other-model", created_at=datetime(2026, 3, 6, 8, 0, tzinfo=UTC))],
    )

    response = client.get(TUTOR_CALLS, headers=headers(space_id=own_space))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert [item["model"] for item in body["items"]] == ["own-model"]
    assert "other-model" not in response.text


# ---------------------------------------------------------------------------
# GET /api/v1/platform/pii/stats
# ---------------------------------------------------------------------------
def test_pii_stats_admin_aggregates(client: TestClient, app: Any) -> None:
    space_id = uuid4()
    insert_pii_logs(
        app,
        space_id,
        [
            {
                "entity_count": 2,
                "policy": "scrub_required",
                "created_at": datetime.now(UTC) - timedelta(hours=3),
            },
            {
                "entity_count": 3,
                "policy": "scrub_required",
                "created_at": datetime.now(UTC) - timedelta(hours=2),
            },
            {
                "entity_count": 0,
                "policy": "allow_external_raw",
                "created_at": datetime.now(UTC) - timedelta(hours=1),
            },
        ],
    )

    response = client.get(
        PLATFORM_PII_STATS,
        headers=headers(role="admin", space_id=space_id),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["space_id"] == str(space_id)
    assert body["days"] == 30
    assert body["total_count"] == 3
    assert body["total_entity_count"] == 5
    buckets = {bucket["policy"]: bucket for bucket in body["by_policy"]}
    assert buckets["scrub_required"] == {
        "policy": "scrub_required",
        "count": 2,
        "entity_count": 5,
    }
    assert buckets["allow_external_raw"] == {
        "policy": "allow_external_raw",
        "count": 1,
        "entity_count": 0,
    }
    assert [bucket["policy"] for bucket in body["by_policy"]] == [
        "allow_external_raw",
        "scrub_required",
    ]
    # Aggregates only: no document id, plaintext or mapping leaks out.
    assert "document_id" not in body
    assert "text" not in body
    assert "mapping" not in response.text


def test_pii_stats_member_forbidden(client: TestClient) -> None:
    response = client.get(
        PLATFORM_PII_STATS,
        headers=headers(role="member", space_id=uuid4()),
    )

    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "admin_required"


def test_pii_stats_empty_space_returns_zero(client: TestClient) -> None:
    response = client.get(
        PLATFORM_PII_STATS,
        headers=headers(role="admin", space_id=uuid4()),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_count"] == 0
    assert body["total_entity_count"] == 0
    assert body["by_policy"] == []


@pytest.mark.parametrize("days", [0, -1, 366, 1000])
def test_pii_stats_invalid_days_is_422(client: TestClient, days: int) -> None:
    response = client.get(
        PLATFORM_PII_STATS,
        params={"days": days},
        headers=headers(role="admin", space_id=uuid4()),
    )

    assert response.status_code == 422, response.text


def test_pii_stats_days_window_excludes_old_rows(client: TestClient, app: Any) -> None:
    space_id = uuid4()
    insert_pii_logs(
        app,
        space_id,
        [
            {
                "entity_count": 7,
                "policy": "scrub_required",
                "created_at": datetime.now(UTC) - timedelta(days=10),
            },
            {
                "entity_count": 1,
                "policy": "scrub_required",
                "created_at": datetime.now(UTC) - timedelta(minutes=5),
            },
        ],
    )

    fresh = client.get(
        PLATFORM_PII_STATS,
        params={"days": 1},
        headers=headers(role="admin", space_id=space_id),
    )
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["total_count"] == 1
    assert fresh.json()["total_entity_count"] == 1

    wide = client.get(
        PLATFORM_PII_STATS,
        params={"days": 30},
        headers=headers(role="admin", space_id=space_id),
    )
    assert wide.status_code == 200, wide.text
    assert wide.json()["total_count"] == 2
    assert wide.json()["total_entity_count"] == 8


def test_pii_stats_are_space_scoped(client: TestClient, app: Any) -> None:
    own_space = uuid4()
    other_space = uuid4()
    insert_pii_logs(
        app,
        own_space,
        [
            {
                "entity_count": 4,
                "policy": "scrub_required",
                "created_at": datetime.now(UTC) - timedelta(minutes=10),
            }
        ],
    )
    insert_pii_logs(
        app,
        other_space,
        [
            {
                "entity_count": 9,
                "policy": "scrub_required",
                "created_at": datetime.now(UTC) - timedelta(minutes=10),
            }
        ],
    )

    response = client.get(
        PLATFORM_PII_STATS,
        headers=headers(role="admin", space_id=own_space),
    )

    assert response.status_code == 200, response.text
    assert response.json()["total_count"] == 1
    assert response.json()["total_entity_count"] == 4


# ---------------------------------------------------------------------------
# GET /api/v1/platform/killswitch
# ---------------------------------------------------------------------------
def test_killswitch_reports_memory_kv_backend(client: TestClient) -> None:
    space_id = uuid4()

    response = client.get(
        PLATFORM_KILLSWITCH,
        headers=headers(role="admin", space_id=space_id),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    # No Redis is configured in tests: ``build_kv`` injects ``InMemoryKV``.
    assert body["kv_backend"] == "memory"
    # Existing read fields stay untouched.
    assert body["space_id"] == str(space_id)
    assert body["global_all_writes"] is False
    assert body["memory_overrides"] == {}
    assert body["redis_mirror"] == {}
    # <-- still true because InMemoryKV counts as "injected"; kv_backend is the
    #     field that tells an operator the mirror is process-local.
    assert body["redis_enabled"] is True
    assert isinstance(body["config"], dict)


# ---------------------------------------------------------------------------
# space guard
# ---------------------------------------------------------------------------
def test_read_endpoints_without_space_are_401(client: TestClient) -> None:
    no_space = {"X-Role": "admin", "X-User-Id": str(uuid4())}

    for url in (TUTOR_CALLS, PLATFORM_PII_STATS, PLATFORM_KILLSWITCH):
        response = client.get(url, headers=no_space)
        assert response.status_code == 401, (url, response.text)
        assert response.json()["error"]["code"] == "space_required"

# ---------------------------------------------------------------------------
# Admin authority: identity ``platform_role`` (not the JWT claim) decides
# ---------------------------------------------------------------------------
def seed_platform_user(app: Any, *, platform_role: str, email: str) -> UUID:
    """Insert one active user row and return its id (separate short-lived loop)."""

    async def _do() -> UUID:
        async with app.state.db.session() as session:
            user = User(
                email=email,
                password_hash="x",
                is_active=True,
                platform_role=platform_role,
            )
            session.add(user)
            await session.flush()
            return user.id

    return run(_do())


def test_pii_stats_real_platform_admin_with_space_role_token(
    client: TestClient, app: Any
) -> None:
    """A DB ``platform_role='admin'`` row passes even when the token says owner.

    identity only signs the space role into the JWT, so this is exactly how the
    real platform administrator reaches the admin surface.
    """

    space_id = uuid4()
    admin_id = seed_platform_user(
        app, platform_role="admin", email="read-platform-admin@example.com"
    )

    response = client.get(
        PLATFORM_PII_STATS,
        headers=headers(role="owner", space_id=space_id, user_id=admin_id),
    )

    assert response.status_code == 200, response.text
    assert response.json()["space_id"] == str(space_id)
    assert response.json()["total_count"] == 0


def test_pii_stats_regular_user_with_admin_claim_is_forbidden(
    client: TestClient, app: Any
) -> None:
    """The claim alone must not grant anything once identity can answer."""

    student_id = seed_platform_user(
        app, platform_role="student", email="read-platform-student@example.com"
    )

    response = client.get(
        PLATFORM_PII_STATS,
        headers=headers(role="admin", space_id=uuid4(), user_id=student_id),
    )

    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "admin_required"


def test_pii_stats_falls_back_to_claim_without_identity(
    client: TestClient, monkeypatch
) -> None:
    from app.modules.platform import api as platform_api

    monkeypatch.setattr(platform_api, "_identity_contract", lambda: None)

    allowed = client.get(
        PLATFORM_PII_STATS,
        headers=headers(role="admin", space_id=uuid4()),
    )
    assert allowed.status_code == 200, allowed.text

    denied = client.get(
        PLATFORM_PII_STATS,
        headers=headers(role="owner", space_id=uuid4()),
    )
    assert denied.status_code == 403, denied.text
