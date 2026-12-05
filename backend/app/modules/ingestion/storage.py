"""Object storage abstraction for immutable source bytes (P0-11 / A-04).

The ingestion module never writes raw uploads into the database or into
``metadata``. Original PDF/PNG/JPEG bytes go to an *object store* and
``source_documents.storage_uri`` points at the resulting object key:

* :class:`LocalObjectStorage` — filesystem backend, root taken from
  ``parse_storage.local_root`` (default ``/opt/personal-ai-learning/data/objects``,
  overridable with ``APP_STORAGE_LOCAL_ROOT`` when the configured value is the
  shipped default). Keys are validated so a caller can never escape the root.
* :class:`S3ObjectStorage` — S3-compatible **placeholder**. It validates the
  bucket configuration but refuses every operation with a readable
  ``provider_unavailable`` error until a real SDK client is wired (that is a
  deployment/vendor step, not a code path we can guess).

The protocol is deliberately tiny (``put`` / ``get`` / ``delete`` / ``uri``) so a
test can inject an in-memory implementation and so a production adapter (S3,
MinIO, OSS) is a drop-in replacement: ``build_object_storage`` is the single
place that reads configuration.

Configuration section (``config_registry.parse_storage``)::

    {
      "backend": "local",              // "local" | "s3"
      "local_root": "/opt/personal-ai-learning/data/objects",
      "s3": {"bucket": "", "prefix": "objects", "region": "", "endpoint_url": ""}
    }
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from app.kernel.errors import ValidationFailed
from app.modules.ingestion.options import merged_section
from app.modules.ingestion.state import ProviderUnavailable, StorageObjectNotFound

#: Default filesystem root (project book 12.1: local source-object retention).
DEFAULT_LOCAL_ROOT = "/opt/personal-ai-learning/data/objects"
#: Environment knob for the local root; only used when the configured value is
#: still the shipped default (explicit configuration always wins).
LOCAL_ROOT_ENV = "APP_STORAGE_LOCAL_ROOT"

DEFAULT_STORAGE: dict[str, Any] = {
    "backend": "local",
    "local_root": DEFAULT_LOCAL_ROOT,
    "s3": {"bucket": "", "prefix": "objects", "region": "", "endpoint_url": ""},
}

#: Mime -> file extension for the object key (never trusted for routing).
_EXTENSIONS: dict[str, str] = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "text/markdown": ".md",
    "text/plain": ".txt",
}

_URI_SCHEME_SEP = "://"


@runtime_checkable
class ObjectStorage(Protocol):
    """Minimal immutable-object store used by the ingestion pipeline."""

    backend: str

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        """Persist ``data`` under ``key`` and return its ``storage_uri``."""

    def get(self, key: str) -> bytes:
        """Return the stored bytes (``StorageObjectNotFound`` when absent)."""

    def delete(self, key: str) -> bool:
        """Remove one object; ``True`` when something was deleted."""

    def uri(self, key: str) -> str:
        """Render the URI stored in ``source_documents.storage_uri``."""


# --------------------------------------------------------------------- keys
def normalize_mime(mime: str | None) -> str:
    """Lower-case a mime type and drop parameters (``; charset=...``)."""

    value = str(mime or "").strip().lower()
    return value.split(";", 1)[0].strip() or "application/octet-stream"


def extension_for(mime: str | None, name: str | None = None) -> str:
    """Return a short, safe extension for an object key."""

    normalized = normalize_mime(mime)
    extension = _EXTENSIONS.get(normalized)
    if extension:
        return extension
    suffix = PurePosixPath(str(name or "").replace("\\", "/")).suffix.lower()
    if 1 < len(suffix) <= 8 and all(char.isalnum() or char == "." for char in suffix):
        return suffix
    return ".bin"


def object_key(space_id: UUID | str, sha256: str, *, mime: str | None, name: str | None) -> str:
    """Deterministic, space-scoped key: ``<space>/<sha2>/<sha256><ext>``."""

    digest = str(sha256 or "").strip().lower()
    if len(digest) < 8 or any(char not in "0123456789abcdef" for char in digest):
        raise ValidationFailed("invalid_sha256", "对象 key 需要合法的 sha256 摘要")
    return f"{space_id}/{digest[:2]}/{digest}{extension_for(mime, name)}"


def storage_key_from_uri(uri: str | None) -> str | None:
    """Extract the object key from a ``local://`` / ``s3://bucket/`` URI."""

    value = str(uri or "").strip()
    if not value:
        return None
    if _URI_SCHEME_SEP not in value:
        return value
    scheme, _, remainder = value.partition(_URI_SCHEME_SEP)
    if scheme.lower() == "local":
        return remainder or None
    if scheme.lower() == "s3":
        _bucket, _, key = remainder.partition("/")
        return key or None
    return remainder or None


def _safe_key(key: str) -> PurePosixPath:
    """Validate one object key: relative, no ``..``, no absolute/drive prefix."""

    raw = str(key or "").strip()
    if not raw:
        raise ValidationFailed("invalid_storage_key", "对象 key 不能为空")
    if raw.startswith(("/", "\\")) or ":" in raw.split("/", 1)[0]:
        raise ValidationFailed(
            "invalid_storage_key",
            "对象 key 必须是相对路径（不能是绝对路径或带盘符）",
            details={"key": raw[:200]},
        )
    portable = raw.replace("\\", "/")
    parts = [part for part in portable.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ValidationFailed(
            "invalid_storage_key",
            "对象 key 不能包含 ..（禁止越出存储根目录）",
            details={"key": raw[:200]},
        )
    if not parts:
        raise ValidationFailed("invalid_storage_key", "对象 key 不能为空")
    return PurePosixPath(*parts)


# ------------------------------------------------------------------ backends
class LocalObjectStorage:
    """Filesystem object store with atomic writes and path-traversal guards."""

    backend = "local"

    def __init__(self, root: str | Path = DEFAULT_LOCAL_ROOT) -> None:
        self.root = Path(root).expanduser()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<LocalObjectStorage root={str(self.root)!r}>"

    # ---------------------------------------------------------------- paths
    def path_for(self, key: str) -> Path:
        relative = _safe_key(key)
        root = self.root.resolve()
        candidate = (root / Path(*relative.parts)).resolve()
        if candidate != root and root not in candidate.parents:
            raise ValidationFailed(
                "invalid_storage_key",
                "对象 key 解析后越出存储根目录",
                details={"key": str(relative)[:200]},
            )
        return candidate

    # ------------------------------------------------------------ protocol
    def uri(self, key: str) -> str:
        return f"local://{_safe_key(key).as_posix()}"

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        target = self.path_for(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Write-then-rename keeps a crash from leaving a half-written object.
        temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        try:
            temporary.write_bytes(bytes(data))
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                temporary.unlink(missing_ok=True)
        return self.uri(key)

    def get(self, key: str) -> bytes:
        target = self.path_for(key)
        try:
            return target.read_bytes()
        except FileNotFoundError as exc:
            raise StorageObjectNotFound(
                "storage_object_not_found",
                "对象存储中不存在该 key",
                details={"key": str(_safe_key(key))},
            ) from exc

    def delete(self, key: str) -> bool:
        target = self.path_for(key)
        if not target.exists():
            return False
        target.unlink(missing_ok=True)
        return True

    def exists(self, key: str) -> bool:
        return self.path_for(key).exists()


class S3ObjectStorage:
    """S3-compatible placeholder.

    Configuration is validated so a misconfigured deployment fails loudly and
    readably; the actual SDK/SigV4 transport is intentionally **not** guessed.
    Until it is wired every operation raises ``provider_unavailable`` — the
    binary parse chain then fails into the pending-confirmation queue instead of
    silently dropping the upload.
    """

    backend = "s3"

    def __init__(
        self,
        *,
        bucket: str = "",
        prefix: str = "objects",
        region: str = "",
        endpoint_url: str = "",
        access_key_env: str = "",
        secret_key_env: str = "",
    ) -> None:
        self.bucket = str(bucket or "").strip()
        self.prefix = str(prefix or "").strip().strip("/")
        self.region = str(region or "").strip()
        self.endpoint_url = str(endpoint_url or "").strip()
        self.access_key_env = str(access_key_env or "").strip()
        self.secret_key_env = str(secret_key_env or "").strip()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<S3ObjectStorage bucket={self.bucket!r} prefix={self.prefix!r}>"

    def uri(self, key: str) -> str:
        relative = _safe_key(key).as_posix()
        bucket = self.bucket or "unconfigured"
        return f"s3://{bucket}/{relative}"

    def _unavailable(self, action: str) -> ProviderUnavailable:
        return ProviderUnavailable(
            "s3_storage_placeholder",
            (
                f"S3 兼容对象存储尚未接入（{action} 未执行）：请配置 parse_storage.s3.bucket "
                "并接入 SDK/凭据后启用；当前上传请使用 local 后端"
            ),
            details={
                "backend": "s3",
                "bucket": self.bucket,
                "prefix": self.prefix,
                "region": self.region,
                "endpoint_url": self.endpoint_url,
                "access_key_env": self.access_key_env,
                "secret_key_env": self.secret_key_env,
            },
        )

    def put(self, key: str, data: bytes, *, content_type: str | None = None) -> str:
        raise self._unavailable("put")

    def get(self, key: str) -> bytes:
        raise self._unavailable("get")

    def delete(self, key: str) -> bool:
        raise self._unavailable("delete")


# --------------------------------------------------------------------- factory
def storage_config(config: Any, space_id: UUID | str | None) -> dict[str, Any]:
    """Effective ``parse_storage`` section (defaults merged, space override wins)."""

    section = merged_section(config, space_id, "parse_storage", DEFAULT_STORAGE)
    if not isinstance(section, dict):  # pragma: no cover - merged_section guards
        return dict(DEFAULT_STORAGE)
    return section


def resolve_local_root(section: dict[str, Any] | None = None) -> str:
    """Resolve the local object root from config, environment, then default.

    Precedence: an explicitly configured non-default path > ``APP_STORAGE_LOCAL_ROOT``
    > the shipped default. The environment override exists so a dev/test checkout
    does not have to write under ``/opt`` while production keeps the documented
    default.
    """

    configured = ""
    if isinstance(section, dict):
        configured = str(section.get("local_root") or "").strip()
    if configured and configured != DEFAULT_LOCAL_ROOT:
        return configured
    from_env = os.environ.get(LOCAL_ROOT_ENV, "").strip()
    if from_env:
        return from_env
    return configured or DEFAULT_LOCAL_ROOT


def build_object_storage(config: Any, space_id: UUID | str | None) -> ObjectStorage:
    """Build the configured backend; unknown backends fall back to local."""

    section = storage_config(config, space_id)
    backend = str(section.get("backend") or "local").strip().lower()
    if backend in {"s3", "s3_compatible", "minio"}:
        s3 = section.get("s3")
        s3_conf = s3 if isinstance(s3, dict) else {}
        return S3ObjectStorage(
            bucket=str(s3_conf.get("bucket") or ""),
            prefix=str(s3_conf.get("prefix") or "objects"),
            region=str(s3_conf.get("region") or ""),
            endpoint_url=str(s3_conf.get("endpoint_url") or ""),
            access_key_env=str(s3_conf.get("access_key_env") or ""),
            secret_key_env=str(s3_conf.get("secret_key_env") or ""),
        )
    return LocalObjectStorage(resolve_local_root(section))


__all__ = [
    "DEFAULT_LOCAL_ROOT",
    "DEFAULT_STORAGE",
    "LOCAL_ROOT_ENV",
    "LocalObjectStorage",
    "ObjectStorage",
    "S3ObjectStorage",
    "build_object_storage",
    "extension_for",
    "normalize_mime",
    "object_key",
    "resolve_local_root",
    "storage_config",
    "storage_key_from_uri",
]