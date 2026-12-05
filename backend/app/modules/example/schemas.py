"""Response schemas for the example routes."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ModuleInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    version: str
    prefix: str | None


class ContextInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID | None
    space_id: UUID | None
    role: str
    request_id: str
    trace_id: str


class PingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pong: bool
    module: ModuleInfo
    context: ContextInfo
    service_message: str