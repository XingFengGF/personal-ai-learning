"""Bootstrap the first platform administrator (``platform_role='admin'``).

Audit finding: ``docs/audits/backend-core.md`` §7-P2-5 / §4.2 — ``register`` always
writes ``platform_role='student', is_active=False`` and there is no API path that
creates an ``admin``. Because ``users`` carries the partial unique index
``uq_users_single_platform_admin`` (at most one platform admin), deployments used
to need hand-written SQL (or an Alembic data migration) before
``require_platform_admin`` ever worked.

Usage (from ``backend/``)::

    uv run python -m scripts.create_admin --email admin@example.com --password '<secret>'
    APP_ADMIN_PASSWORD='<secret>' uv run python -m scripts.create_admin --email admin@example.com
    uv run python -m scripts.create_admin --email admin@example.com      # prompts, no echo

Behaviour:

* **No hard-coded password** — the value comes from ``--password``, the
  ``ADMIN_PASSWORD`` environment variable, or an interactive ``getpass`` prompt.
  It is never printed, logged or stored anywhere except as a bcrypt hash.
* **Idempotent** — an existing user with that e-mail is promoted to ``admin`` and
  activated; a second run keeps the same ``user_id``, keeps the existing password
  unless ``--update-password`` is passed, and reports ``created=false``.
* **Fail-closed** — a second admin (the unique index) is reported as a conflict
  instead of silently demoting somebody.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.kernel.config.settings import Settings
from app.kernel.db.database import Database
from app.kernel.errors import AppError, Conflict
from app.modules.identity.models import User
from app.modules.identity.security import PasswordHasher
from app.modules.identity.utils import normalize_email, validate_password_strength

PLATFORM_ADMIN = "admin"
PASSWORD_ENV = "ADMIN_PASSWORD"


@dataclass(frozen=True, slots=True)
class AdminResult:
    """Outcome of :func:`ensure_platform_admin`; never contains the password."""

    user_id: UUID
    email: str
    platform_role: str
    is_active: bool
    created: bool
    promoted: bool
    activated: bool
    password_updated: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": str(self.user_id),
            "email": self.email,
            "platform_role": self.platform_role,
            "is_active": self.is_active,
            "created": self.created,
            "promoted": self.promoted,
            "activated": self.activated,
            "password_updated": self.password_updated,
        }


def render(result: AdminResult) -> str:
    """Human-readable one-liner (no credentials)."""

    action = "已创建" if result.created else "已更新"
    return (
        f"{action}平台管理员：{result.email} "
        f"(user_id={result.user_id}, platform_role={result.platform_role}, "
        f"is_active={result.is_active}, created={result.created}, "
        f"promoted={result.promoted}, activated={result.activated})"
    )


async def ensure_platform_admin(
    db: Database,
    *,
    email: str,
    password: str,
    display_name: str | None = None,
    update_password: bool = False,
    hasher: PasswordHasher | None = None,
) -> AdminResult:
    """Create or promote/activate the platform admin identified by ``email``.

    The caller owns the :class:`Database` lifecycle; this function only opens one
    session and commits through it, so it is directly usable from tests with a
    temporary SQLite file.
    """

    normalized = normalize_email(email)
    validate_password_strength(password)
    hasher = hasher or PasswordHasher()
    label = (display_name or "").strip() or None

    created = False
    promoted = False
    activated = False
    password_updated = False

    async with db.session() as session:
        user = await session.scalar(select(User).where(User.email == normalized))
        if user is None:
            user = User(
                email=normalized,
                password_hash=hasher.hash(password),
                display_name=label,
                is_active=True,
                platform_role=PLATFORM_ADMIN,
            )
            session.add(user)
            created = True
            activated = True
            password_updated = True
        else:
            promoted = user.platform_role != PLATFORM_ADMIN
            activated = not bool(user.is_active)
            user.platform_role = PLATFORM_ADMIN
            user.is_active = True
            if label:
                user.display_name = label
            if update_password:
                user.password_hash = hasher.hash(password)
                password_updated = True
        try:
            await session.flush()
        except IntegrityError as exc:
            raise Conflict(
                "platform_admin_exists",
                "已存在另一个平台管理员（users 上「最多一个 admin」的唯一索引拒绝写入）",
                details={"email": normalized},
            ) from exc
        return AdminResult(
            user_id=user.id,
            email=user.email,
            platform_role=user.platform_role,
            is_active=bool(user.is_active),
            created=created,
            promoted=promoted,
            activated=activated,
            password_updated=password_updated,
        )


def _resolve_password(explicit: str | None) -> str:
    if explicit:
        return explicit
    from_env = os.environ.get(PASSWORD_ENV, "")
    if from_env:
        return from_env
    if not sys.stdin.isatty():
        raise SystemExit(
            "缺少密码：请用 --password、环境变量 ADMIN_PASSWORD，或在交互终端里运行"
        )
    return getpass.getpass("平台管理员密码（不会回显）：")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="创建/提升首个平台管理员（幂等，不写死密码）",
    )
    parser.add_argument("--email", required=True, help="管理员邮箱")
    parser.add_argument(
        "--password",
        default=None,
        help=f"密码；省略时读 {PASSWORD_ENV} 或交互输入（不会回显/打印）",
    )
    parser.add_argument("--display-name", default=None, help="显示名（可选）")
    parser.add_argument(
        "--update-password",
        action="store_true",
        help="用户已存在时同时重置密码（默认保留原密码）",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="覆盖 APP_DATABASE_URL；默认用 Settings()",
    )
    parser.add_argument(
        "--skip-create-tables",
        action="store_true",
        help="不执行 create_all（生产用 Alembic 时建议加上）",
    )
    parser.add_argument("--json", action="store_true", help="只输出 JSON 结果")
    return parser


async def _run(args: argparse.Namespace, password: str) -> AdminResult:
    settings = Settings()
    url = args.database_url or settings.database_url
    db = Database(url)
    try:
        if not args.skip_create_tables:
            await db.create_all()
        return await ensure_platform_admin(
            db,
            email=args.email,
            password=password,
            display_name=args.display_name,
            update_password=args.update_password,
        )
    finally:
        await db.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    password = _resolve_password(args.password)
    try:
        result = asyncio.run(_run(args, password))
    except AppError as exc:
        print(
            json.dumps(
                {"ok": False, "code": exc.code, "message": exc.message},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1
    if args.json:
        print(json.dumps({"ok": True, **result.to_dict()}, ensure_ascii=False))
    else:
        print(render(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())