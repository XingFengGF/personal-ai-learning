"""Process-level settings loaded from ``APP_*`` environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Deployment settings.

    Secrets have development defaults so a fresh checkout runs; production must
    override ``APP_JWT_SECRET`` and ``APP_GATEWAY_API_KEY``.
    """

    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "个人 AI 学习与成长系统"
    env: Literal["dev", "test", "prod"] = "dev"

    database_url: str = "sqlite+aiosqlite:///./dev.db"
    redis_url: str | None = None
    # 可选 ARQ 异步通道（默认关闭）。关闭时任务创建仍走原来的 BackgroundTasks
    # + DB 轮询 worker，行为与接线前完全一致；开启但 Redis 不可用时自动回退。
    arq_enabled: bool = False

    jwt_secret: str = "dev-insecure-secret-change-me"
    jwt_algorithm: str = "HS256"
    access_min: int = 15
    refresh_days: int = 7

    # Self-hosted LLM gateway. All four fields are deliberately empty by default:
    # a fresh checkout boots, the settings page shows "未连接 / 未配置", and the
    # operator fills ``.env`` later. ``gateway_api_key`` stays server-only — it is
    # never persisted and never returned by any API (see docs/integrations/ai_config.md).
    gateway_base_url: str = ""
    gateway_api_key: str = ""
    gateway_default_model: str = ""
    # Process-local ``GET /v1/models`` cache TTL in seconds (0 disables caching).
    gateway_models_ttl_s: int = 60

    #: 统计标定回写开关（Wave 1 契约）：默认关闭，通过
    #: ``APP_CALIBRATION_ENABLED=true`` 显式开启。关闭时既有路径不读取
    #: ``questions.statistical_difficulty``，也不写 ``calibration_params``，
    #: 人工 ``difficulty`` 与选题/排程行为保持原样。
    calibration_enabled: bool = False

    # 开发期身份头（``X-User-Id`` / ``X-Space-Id`` / ``X-Role``）开关。默认 True
    # 只是为了「新鲜 checkout 能直接跑」；它**只在非生产环境生效**：
    # * :meth:`_disable_dev_auth_in_prod` 在 ``env == "prod"`` 时把开关强制为 False；
    # * :class:`~app.kernel.http.middleware.RequestContextMiddleware` 在 prod 下
    #   无条件忽略这些头并返回 401 ``dev_auth_forbidden``（即使本开关为 True），
    #   因此生产漏配 ``APP_DEV_AUTH_ENABLED`` 也不会变成「任意人可伪造 admin」。
    #   见 docs/audits/backend-core.md §5.4 / §7-P1-4。
    dev_auth_enabled: bool = True
    cors_origins: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _disable_dev_auth_in_prod(self) -> "Settings":
        """Production never authenticates via development headers."""

        if self.env == "prod" and self.dev_auth_enabled:
            self.dev_auth_enabled = False
        return self

    @model_validator(mode="after")
    def _reject_weak_jwt_secret_in_prod(self) -> "Settings":
        """prod 必须替换开发默认 JWT 密钥，防止离线伪造任意身份（S1）。

        开发/测试环境保留弱默认值以便 fresh checkout 直接跑；一旦 ``env=prod``，
        沿用 ``dev-insecure-*`` 或过短密钥会让服务直接启动失败，而不是带着可被
        暴力破解的签名密钥上线。
        """

        if self.env != "prod":
            return self
        secret = self.jwt_secret.strip()
        if secret.lower().startswith("dev-insecure") or secret in {
            "change-me",
            "secret",
            "changeme",
        }:
            raise ValueError(
                "prod 环境 APP_JWT_SECRET 不能是开发默认值；请生成一个随机强密钥"
            )
        if len(secret) < 32:
            raise ValueError(
                "prod 环境 APP_JWT_SECRET 至少需要 32 个字符；"
                "可用 `openssl rand -hex 32` 生成"
            )
        return self

    @model_validator(mode="after")
    def _reject_wildcard_cors_in_prod(self) -> "Settings":
        """Fail closed: production must not wildcard CORS origins.

        ``cors_origins=["*"]`` hands every origin on the internet a browser-side
        session, so a leaked ``APP_CORS_ORIGINS`` value must stop the boot instead
        of silently widening access. Same-origin deployments leave the list empty.
        """

        if self.env == "prod" and "*" in self.cors_origins:
            raise ValueError(
                "prod 环境 cors_origins 不能包含 '*': 公网不要开 CORS 通配；"
                "请显式列出前端源，同源部署留空即可"
            )
        return self

    @property
    def is_dev(self) -> bool:
        return self.env == "dev"

    @property
    def is_test(self) -> bool:
        return self.env == "test"

    @property
    def is_prod(self) -> bool:
        return self.env == "prod"