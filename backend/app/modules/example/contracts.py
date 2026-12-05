"""Public contract of the example module.

Other modules may import this file (``app.modules.example.contracts``) and ask
the kernel for the service. Internal modules such as ``service`` or ``models``
are private to this module.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ExampleGreeting:
    message: str
    module_version: str


class ExampleService(ABC):
    """Tiny service used to prove cross-module DI works."""

    @abstractmethod
    def greeting(self) -> ExampleGreeting:
        """Return a deterministic greeting."""