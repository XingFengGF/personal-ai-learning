"""Parse task states, legal transitions and module errors.

The allowed transition table *is* the state machine: any code path that changes
``parse_tasks.status`` goes through :func:`assert_transition`, so an illegal leap
(e.g. ``queued → succeeded``) fails loudly instead of silently corrupting
retry/accounting.
"""

from __future__ import annotations

from enum import Enum

from app.kernel.errors import AppError, Forbidden, NotFound


class TaskStatus(str, Enum):
    QUEUED = "queued"
    SUBMITTED = "submitted"
    POLLING = "polling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_TASK_STATUSES: tuple[str, ...] = (
    TaskStatus.QUEUED.value,
    TaskStatus.SUBMITTED.value,
    TaskStatus.POLLING.value,
)
TERMINAL_TASK_STATUSES: tuple[str, ...] = (
    TaskStatus.SUCCEEDED.value,
    TaskStatus.FAILED.value,
    TaskStatus.CANCELLED.value,
)

#: ``failed → queued`` is the manual/automatic retry edge; ``polling → queued``
#: is a confidence-triggered fallback re-route; ``succeeded → failed`` covers a
#: crash between "external result accepted" and "chunks persisted".
_ALLOWED: dict[str, frozenset[str]] = {
    TaskStatus.QUEUED.value: frozenset(
        {TaskStatus.SUBMITTED.value, TaskStatus.FAILED.value, TaskStatus.CANCELLED.value}
    ),
    TaskStatus.SUBMITTED.value: frozenset(
        {
            TaskStatus.POLLING.value,
            TaskStatus.QUEUED.value,
            TaskStatus.FAILED.value,
            TaskStatus.CANCELLED.value,
        }
    ),
    TaskStatus.POLLING.value: frozenset(
        {
            TaskStatus.SUCCEEDED.value,
            TaskStatus.QUEUED.value,
            TaskStatus.FAILED.value,
            TaskStatus.CANCELLED.value,
        }
    ),
    TaskStatus.SUCCEEDED.value: frozenset({TaskStatus.FAILED.value}),
    TaskStatus.FAILED.value: frozenset({TaskStatus.QUEUED.value}),
    TaskStatus.CANCELLED.value: frozenset(),
}


class IngestionError(AppError):
    code = "ingestion_error"
    status_code = 400


class InvalidTaskTransition(IngestionError):
    code = "invalid_task_transition"
    status_code = 409


class ParseFailed(IngestionError):
    code = "parse_failed"
    status_code = 502


class ProviderUnavailable(IngestionError):
    code = "provider_unavailable"
    status_code = 503


class PayloadTooLarge(IngestionError):
    """Uploaded bytes exceed ``parse_upload.max_bytes`` (HTTP 413)."""

    code = "content_too_large"
    status_code = 413


class PiiScrubRequired(IngestionError):
    code = "pii_scrub_required"
    status_code = 422


class BudgetExceeded(IngestionError):
    code = "budget_exceeded"
    status_code = 402


class EmbeddingUnavailable(IngestionError):
    code = "embedding_provider_unavailable"
    status_code = 503


class MissingSpace(Forbidden):
    code = "space_required"


class DocumentNotFound(NotFound):
    code = "document_not_found"


class TaskNotFound(NotFound):
    code = "parse_task_not_found"


class ChunkNotFound(NotFound):
    code = "chunk_not_found"


class StorageObjectNotFound(NotFound):
    code = "storage_object_not_found"


def assert_transition(current: str, target: str) -> None:
    """Raise :class:`InvalidTaskTransition` unless ``current → target`` is legal."""

    if current == target:
        return
    allowed = _ALLOWED.get(current)
    if allowed is None:
        raise InvalidTaskTransition(
            "invalid_task_transition",
            f"未知解析任务状态 {current!r}",
            details={"current": current, "target": target},
        )
    if target not in allowed:
        raise InvalidTaskTransition(
            "invalid_task_transition",
            f"非法状态跃迁 {current} → {target}",
            details={"current": current, "target": target, "allowed": sorted(allowed)},
        )


def is_active(status: str) -> bool:
    return status in ACTIVE_TASK_STATUSES


def is_terminal(status: str) -> bool:
    return status in TERMINAL_TASK_STATUSES


def is_retryable(status: str, attempt_count: int, max_attempts: int) -> bool:
    return status in (TaskStatus.FAILED.value, TaskStatus.CANCELLED.value) and (
        attempt_count < max_attempts
    )