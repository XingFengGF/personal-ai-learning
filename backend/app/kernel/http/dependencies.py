"""Convenience re-exports for route dependencies.

Modules can use either ``from app.kernel.http.security import space_guard`` or
``from app.kernel.http.dependencies import require_space``; both refer to the
same contextvar-based guard.
"""

from app.kernel.http.security import (
    RequireSpace,
    SpaceGuard,
    assert_space,
    require_space,
    space_guard,
)

__all__ = [
    "RequireSpace",
    "SpaceGuard",
    "assert_space",
    "require_space",
    "space_guard",
]