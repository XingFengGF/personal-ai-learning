"""Shared kernel: the stable contract surface for all business modules."""

from app.kernel.context import ModuleContext, ServiceRegistry
from app.kernel.errors import AppError
from app.kernel.events import EventBus
from app.kernel.module import ModuleSpec
from app.kernel.registry import ModuleRegistry

__all__ = [
    "AppError",
    "EventBus",
    "ModuleContext",
    "ModuleRegistry",
    "ModuleSpec",
    "ServiceRegistry",
]