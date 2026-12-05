"""identity 独占的 4 张核心表 + 2 张契约所需的持久化扩展表。

设计约束（见 DOMAIN_MAP §1.3 / 任务书）：

* 全部继承 :class:`app.kernel.db.base.Base`，带 ``schema_version`` 与时间戳；
* UUID 用 ``sqlalchemy.Uuid``、JSON 用 ``app.kernel.db.types.JSONB``，
  因此 SQLite（测试）与 PostgreSQL（生产）都能建表；
* ``spaces`` / ``space_memberships`` / ``learning_spaces`` / ``space_invitations``
  都是 space 级数据，显式带 ``space_id``；
* 学段差异只存 ``stage_tag`` 字符串，不在这里写任何学段分支。

扩展表说明：项目书只定义了 users / spaces / space_memberships / learning_spaces，
但任务书要求的 API（邀请 token、refresh 轮换）必须有服务端状态，故按
「最小可扩展」补两张表：
``space_invitations``（邀请 token 的哈希与生命周期）与
``refresh_tokens``（refresh 轮换的吊销记录）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin, TimestampMixin
from app.kernel.db.types import JSONB

MEMBERSHIP_ROLES = ("owner", "teacher", "student")
MEMBERSHIP_STATUSES = ("active", "left", "removed")
SPACE_KINDS = ("individual", "class", "mixed")
SPACE_STATUSES = ("active", "archived")
INVITATION_STATUSES = ("pending", "accepted", "revoked")


class User(Base, TimestampMixin, SchemaVersionMixin):
    """账号级数据；``is_active`` 默认 False，必须管理员激活。"""

    __tablename__ = "users"
    __table_args__ = (
        # 全平台最多一个 platform admin（DOMAIN_MAP 1.3 / 项目书 2074–2076）。
        Index(
            "uq_users_single_platform_admin",
            "platform_role",
            unique=True,
            sqlite_where=text("platform_role = 'admin'"),
            postgresql_where=text("platform_role = 'admin'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    email: Mapped[str] = mapped_column(
        String(320), nullable=False, unique=True, index=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    platform_role: Mapped[str] = mapped_column(
        String(32), nullable=False, default="student", server_default="student"
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Space(Base, TimestampMixin, SchemaVersionMixin):
    """space 级数据的主体；``settings`` 结构见 docs/CONTRACTS.md §12。"""

    __tablename__ = "spaces"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('individual', 'class', 'mixed')", name="space_kind"
        ),
        CheckConstraint(
            "status IN ('active', 'archived')", name="space_status"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    stage_tag: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default="individual", server_default="individual"
    )
    owner_user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default="active"
    )


class SpaceMembership(Base, TimestampMixin, SchemaVersionMixin):
    """协作边界：退出只改 ``status``，绝不删除账号个人数据。"""

    __tablename__ = "space_memberships"
    __table_args__ = (
        CheckConstraint(
            "role IN ('owner', 'teacher', 'student')", name="membership_role"
        ),
        CheckConstraint(
            "status IN ('active', 'left', 'removed')", name="membership_status"
        ),
        Index("ix_space_memberships_user_id", "user_id"),
    )

    space_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("spaces.id"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), primary_key=True
    )
    role: Mapped[str] = mapped_column(
        String(20), nullable=False, default="student", server_default="student"
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default="active"
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    guardian_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )


class LearningSpace(Base, TimestampMixin, SchemaVersionMixin):
    """学习空间配置表（DOMAIN_MAP 1.3 只给表名，这里建最小可扩展列）。"""

    __tablename__ = "learning_spaces"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    space_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("spaces.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(64))
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )


class SpaceInvitation(Base, TimestampMixin, SchemaVersionMixin):
    """邀请 token（只存 SHA-256 哈希；明文 token 只在创建响应里出现一次）。"""

    __tablename__ = "space_invitations"
    __table_args__ = (
        CheckConstraint(
            "role IN ('owner', 'teacher', 'student')", name="invitation_role"
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'revoked')", name="invitation_status"
        ),
        Index("ix_space_invitations_space_email", "space_id", "email"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    space_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("spaces.id"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    invited_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id")
    )
    accepted_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id")
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RefreshToken(Base, TimestampMixin, SchemaVersionMixin):
    """refresh 轮换记录：旧 jti 一旦使用即吊销，重放返回 401。"""

    __tablename__ = "refresh_tokens"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    jti: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True
    )
    space_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_jti: Mapped[str | None] = mapped_column(String(64))


__all__ = [
    "LearningSpace",
    "RefreshToken",
    "Space",
    "SpaceInvitation",
    "SpaceMembership",
    "User",
]