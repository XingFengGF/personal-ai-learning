"""Private implementation of the example contract."""

from __future__ import annotations

from app.modules.example.contracts import ExampleGreeting, ExampleService


class DefaultExampleService(ExampleService):
    def greeting(self) -> ExampleGreeting:
        return ExampleGreeting(
            message="example module is alive",
            module_version="0.1.0",
        )