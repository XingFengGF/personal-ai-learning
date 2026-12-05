"""HTTP kernel: middleware, guard, error envelope and kernel routes."""

from app.kernel.http.middleware import RequestContextMiddleware, is_space_required
from app.kernel.http.security import (
    RequireSpace,
    SpaceGuard,
    assert_space,
    require_space,
)

__all__ = [
    "RequestContextMiddleware",
    "RequireSpace",
    "SpaceGuard",
    "assert_space",
    "is_space_required",
    "require_space",
]