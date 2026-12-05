"""Public contracts for this module.

Keep ABCs / dataclasses here when another module must call this module. Other
modules may import only this file, never ``models`` / ``service`` / ``api``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class TemplateService(ABC):
    """Replace with the real cross-module contract."""

    @abstractmethod
    def describe(self) -> str:
        """Return a short description."""