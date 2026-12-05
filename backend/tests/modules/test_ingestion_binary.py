"""P0-11 / P0-12 / P1-18: binary parse chain, pending confirmations, page routing.

Everything here is hermetic: the object store is a ``tmp_path`` filesystem, the
cloud channels are either an injected in-process ``MockCloudProvider`` or an
``httpx.MockTransport``; no socket is opened and no process environment is
mutated.

Coverage map (task acceptance):

* binary upload → object store, ``storage_uri`` points at the key, magic/mime
  page-type classification, 20 MB ceiling (413) and mime whitelist (422);
* provider disabled / not-live → readable ``provider_disabled`` + exactly one
  deduped ``pending_confirmation`` (and a logged degradation when the platform
  service is not registered);
* ``parse_routing.page_type_overrides`` selects different primaries for
  ``scan`` vs ``text``; default configuration issues zero provider requests;
* the cloud adapter still refuses a binary source without a URL and still sends
  nothing while ``live=false``.
"""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select

from app.adapters.parse import (
    LOCAL_TEXT_CHANNEL,
    ParsePollResult,
    ParseProviderRegistry,
    ParseSource,
    ProviderDisabled,
)
from app.adapters.parse.http_json import HttpJsonParseProvider
from app.kernel.config.registry import ConfigRegistry
from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.document import SourceRef
from app.kernel.errors import ValidationFailed
from app.modules.ingestion.models import SourceDocument
from app.modules.ingestion.page_type import (
    PAGE_TYPES,
    classify_page_type,
    detect_format,
)
from app.modules.ingestion.pipeline import DocumentPipeline
from app.modules.ingestion.routing import select_route
from app.modules.ingestion.state import PayloadTooLarge, StorageObjectNotFound
from app.modules.ingestion.storage import (
    LocalObjectStorage,
    storage_key_from_uri,
)
from app.modules.platform.confirmations import SqlPendingConfirmationService
from app.modules.platform.contracts import PendingConfirmationService
from app.modules.platform.models import PendingConfirmation

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32
PENDING_PAYLOAD_KEYS = {"document_id", "task_id", "error_code", "page_type"}


# --------------------------------------------------------------------- fakes
@dataclass
class MockCloudProvider:
    """In-process stand-in for a real vision/text cloud channel.

    Test-only on purpose (``docs/integrations/cloud_parse.md`` keeps production
    adapters honest): it proves the pipeline wiring without any provider terms.
    """

    channel: str
    external: bool = False
    pages: int = 2
    confidence: float = 0.95
    submit_calls: int = 0
    submitted: list[ParseSource] = field(default_factory=list)

    def estimate_credits(self, source: ParseSource, channel_conf: dict[str, Any]) -> float:
        return 0.0

    def submit(self, source: ParseSource, channel_conf: dict[str, Any]) -> str:
        if source.text is None and not source.uri:
            raise ProviderDisabled(self.channel, "binary_source_unsupported")
        self.submit_calls += 1
        self.submitted.append(source)
        return f"{self.channel}-ext-1"

    def poll(self, external_task_id: str) -> ParsePollResult:
        return ParsePollResult(
            status="succeeded",
            payload={
                "nodes": [
                    {
                        "node_type": "text",
                        "content": f"{self.channel} 解析出的第 1 页正文",
                        "page_no": 1,
                        "source_bbox": [0.0, 0.0, 10.0, 10.0],
                    }
                ],
                "page_count": self.pages,
            },
            confidence=self.confidence,
            cost_credits=0.0,
        )


class RecordingConfirmations(PendingConfirmationService):
    """In-memory confirmation queue that records calls and dedupes like SQL."""

    def __init__(self) -> None:
        self.rows: dict[tuple[Any, Any, str, str], dict[str, Any]] = {}
        self.create_calls = 0

    async def create(
        self,
        ctx: RequestContext,
        *,
        kind: str,
        payload: dict[str, Any],
        dedupe_key: str,
    ) -> UUID:
        self.create_calls += 1
        key = (ctx.space_id, ctx.user_id, kind, dedupe_key)
        if key in self.rows:
            return self.rows[key]["id"]
        row = {
            "id": uuid4(),
            "kind": kind,
            "payload": dict(payload),
            "dedupe_key": dedupe_key,
            "status": "pending",
        }
        self.rows[key] = row
        return row["id"]

    async def resolve(self, ctx, confirmation_id, *, accepted, note=None):  # noqa: ANN001
        return None

    def items(self) -> list[dict[str, Any]]:
        return list(self.rows.values())


# ------------------------------------------------------------------ fixtures
@pytest.fixture
def config() -> ConfigRegistry:
    return ConfigRegistry()


@pytest.fixture
def space_id() -> UUID:
    return uuid4()


@pytest.fixture
def store(tmp_path) -> LocalObjectStorage:
    return LocalObjectStorage(tmp_path / "objects")


def allow_unscrubbed_binary(config, space_id) -> None:
    """这些用例测的是「通道/重试」行为，不是二进制脱敏闸门，显式放行。"""

    policy = dict(config.get(space_id, "pii_policy", {}) or {})
    policy["allow_unscrubbed_binary"] = True
    config.set_override(space_id, "pii_policy", policy)


def make_ctx(space_id: UUID | None, *, user_id: UUID | None = None) -> RequestContext:
    return RequestContext(
        user_id=user_id or uuid4(),
        space_id=space_id,
        role="owner",
        request_id="test-request",
        trace_id="test-trace",
    )


def make_pipeline(
    db,
    config: ConfigRegistry,
    *,
    providers: dict | None = None,
    storage: LocalObjectStorage | None = None,
    confirmation_resolver=None,
    http_factory=None,
    scrubber=None,
) -> DocumentPipeline:
    if http_factory is None:

        def http_factory(channel: str, conf: dict):
            raise AssertionError("cloud provider must not be instantiated")

    registry = ParseProviderRegistry(config, http_provider_factory=http_factory)
    return DocumentPipeline(
        db,
        config,
        provider_registry=registry,
        provider_overrides=providers or {},
        scrubber=scrubber,
        storage=storage,
        confirmation_resolver=confirmation_resolver,
    )


def fake_routing(*, primary: str, fallback: str | None = None) -> dict:
    entry: dict[str, Any] = {"primary": primary}
    if fallback:
        entry["fallback"] = fallback
    return {"test_profile": entry}


async def create_binary_doc(
    pipeline: DocumentPipeline,
    ctx: RequestContext,
    *,
    name: str = "scan.pdf",
    mime: str = "application/pdf",
    content: bytes = PDF_BYTES,
    metadata: dict[str, Any] | None = None,
):
    return await pipeline.create_document(
        ctx,
        name=name,
        mime=mime,
        content=content,
        storage_uri=None,
        metadata=metadata or {},
    )


async def create_text_doc(pipeline: DocumentPipeline, ctx: RequestContext, text: str):
    return await pipeline.create_document(
        ctx,
        name="doc.md",
        mime="text/markdown",
        content=text.encode("utf-8"),
        storage_uri=None,
        metadata={},
    )


async def count_pending(db) -> int:
    async with db.session() as session:
        return int(
            (
                await session.execute(
                    select(func.count()).select_from(PendingConfirmation)
                )
            ).scalar_one()
        )


async def end_to_end_pdf(
    pipeline: DocumentPipeline,
    ctx: RequestContext,
    *,
    profile: str | None = "test_profile",
):
    record = await create_binary_doc(pipeline, ctx)
    source = SourceRef(
        source_type="document", source_id=str(record.id), sha256=record.sha256
    )
    snapshot = await pipeline.enqueue(ctx, source, profile=profile)
    return record, await pipeline.process_task(snapshot.id)


# --------------------------------------------------------------- object store
async def test_local_object_storage_roundtrip_and_traversal_guard(store, space_id) -> None:
    key = "space/sha/file.pdf"
    uri = store.put(key, PDF_BYTES, content_type="application/pdf")
    try:
        assert uri == f"local://{key}"
        assert storage_key_from_uri(uri) == key
        assert store.get(key) == PDF_BYTES
        assert store.exists(key) is True
        assert store.delete(key) is True
        assert store.delete(key) is False
        with pytest.raises(StorageObjectNotFound):
            store.get(key)
    finally:
        store.delete(key)

    with pytest.raises(ValidationFailed):
        store.put("../escape.bin", b"x")
    with pytest.raises(ValidationFailed):
        store.put("/etc/passwd", b"x")
    assert space_id  # fixture used for a stable signature


# ------------------------------------------------------- upload + page type
async def test_binary_uploads_are_stored_and_classified(db, config, space_id, store) -> None:
    pipeline = make_pipeline(db, config, storage=store)
    ctx = make_ctx(space_id)

    pdf = await create_binary_doc(pipeline, ctx, name="scan_2024.pdf")
    key = storage_key_from_uri(pdf.storage_uri)
    assert key and store.get(key) == PDF_BYTES
    assert pdf.size_bytes == len(PDF_BYTES)
    assert pdf.metadata["page_type"] == "scan"
    assert pdf.metadata["binary"] is True

    png = await create_binary_doc(pipeline, ctx, name="screenshot.png", mime="image/png", content=PNG_BYTES)
    assert png.metadata["page_type"] == "photo"
    assert store.get(storage_key_from_uri(png.storage_uri)) == PNG_BYTES

    jpeg = await create_binary_doc(
        pipeline, ctx, name="IMG_0001.jpg", mime="image/jpeg", content=JPEG_BYTES
    )
    assert jpeg.metadata["page_type"] == "photo"

    mixed = await create_binary_doc(
        pipeline,
        ctx,
        name="notes.pdf",
        content=PDF_BYTES + b"% mixed pages\n",
        metadata={"page_type": "mixed"},
    )
    assert mixed.metadata["page_type"] == "mixed"

    text = await create_text_doc(pipeline, ctx, "纯文本正文")
    assert text.metadata["page_type"] == "text"
    assert text.metadata["binary"] is False

    async with db.session() as session:
        row = await session.get(SourceDocument, pdf.id)
    assert row is not None and row.storage_uri == pdf.storage_uri
    assert "text" not in (row.doc_metadata or {})


def test_page_type_classifier_uses_magic_mime_and_config() -> None:
    assert detect_format(PDF_BYTES) == "pdf"
    assert detect_format(PNG_BYTES) == "png"
    assert detect_format(JPEG_BYTES) == "jpeg"
    assert detect_format(b"not-an-image") is None

    # Magic beats a mislabelled mime (a PDF announced as a PNG is still a scan).
    assert classify_page_type(mime="image/png", name="x.png", head=PDF_BYTES) == "scan"
    assert classify_page_type(mime="application/pdf", name="scan.pdf", head=PDF_BYTES) == "scan"
    assert classify_page_type(mime="image/jpeg", name="photo.jpg", head=JPEG_BYTES) == "photo"
    assert classify_page_type(mime="text/markdown", name="a.md") == "text"
    assert classify_page_type(mime="application/pdf", name="a.pdf", head=PDF_BYTES, metadata={"page_type": "mixed"}) == "mixed"
    assert classify_page_type(
        mime="application/pdf",
        name="a.pdf",
        metadata={"page_types": ["text", "scan"]},
    ) == "mixed"

    # Configuration drives the table: no format/mime defaults -> rules.default.
    custom = {
        "default": "text",
        "allowed": list(PAGE_TYPES),
        "mime_defaults": {},
        "mime_prefix_defaults": {},
        "format_defaults": {},
        "filename_hints": {},
    }
    assert classify_page_type(mime="image/png", name="x.png", head=PNG_BYTES, rules=custom) == "text"


async def test_upload_size_and_mime_whitelist(db, config, space_id, store) -> None:
    config.set_override(space_id, "parse_upload", {"max_bytes": 32})
    pipeline = make_pipeline(db, config, storage=store)
    ctx = make_ctx(space_id)

    with pytest.raises(PayloadTooLarge) as too_big:
        await create_binary_doc(pipeline, ctx, content=PDF_BYTES + b"x" * 32)
    assert too_big.value.status_code == 413
    assert too_big.value.code == "content_too_large"

    with pytest.raises(ValidationFailed) as bad_mime:
        await create_binary_doc(
            pipeline, ctx, name="bundle.zip", mime="application/zip", content=b"PK\x03\x04"
        )
    assert bad_mime.value.status_code == 422
    assert bad_mime.value.code == "unsupported_mime"
    # Nothing was written for either rejected upload.
    written = list(store.root.rglob("*")) if store.root.exists() else []
    assert written == []


def _binary_payload(
    content: bytes, *, name: str = "scan.pdf", mime: str = "application/pdf"
) -> dict[str, Any]:
    return {
        "name": name,
        "mime": mime,
        "content_base64": base64.b64encode(content).decode("ascii"),
    }


def _headers(space_id: UUID) -> dict[str, str]:
    return {
        "X-Space-Id": str(space_id),
        "X-User-Id": str(uuid4()),
        "X-Role": "owner",
    }


def test_api_binary_upload_status_codes_and_object_key(client, app, tmp_path) -> None:
    space_id = uuid4()
    app.state.config.set_override(space_id, "parse_upload", {"max_bytes": 1024})
    app.state.config.set_override(
        space_id, "parse_storage", {"local_root": str(tmp_path / "objects")}
    )
    headers = _headers(space_id)

    too_big = client.post(
        "/api/v1/ingestion/documents",
        json=_binary_payload(b"%PDF-1.7" + b"x" * 2048),
        headers=headers,
    )
    assert too_big.status_code == 413, too_big.text
    assert too_big.json()["error"]["code"] == "content_too_large"

    bad_mime = client.post(
        "/api/v1/ingestion/documents",
        json=_binary_payload(b"PK\x03\x04zip", name="bundle.zip", mime="application/zip"),
        headers=headers,
    )
    assert bad_mime.status_code == 422, bad_mime.text
    assert bad_mime.json()["error"]["code"] == "unsupported_mime"

    created = client.post(
        "/api/v1/ingestion/documents",
        json=_binary_payload(PDF_BYTES),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    document = created.json()
    assert document["metadata"]["page_type"] == "scan"
    assert document["storage_uri"].startswith("local://")
    key = storage_key_from_uri(document["storage_uri"])
    stored = LocalObjectStorage(tmp_path / "objects").get(key)
    assert stored == PDF_BYTES

    fetched = client.get(
        f"/api/v1/ingestion/documents/{document['id']}", headers=headers
    )
    assert fetched.status_code == 200
    assert fetched.json()["metadata"]["page_type"] == "scan"


def test_api_pending_lists_parse_failure_items(client, app, tmp_path) -> None:
    space_id = uuid4()
    app.state.config.set_override(
        space_id, "parse_storage", {"local_root": str(tmp_path / "objects")}
    )
    headers = _headers(space_id)

    created = client.post(
        "/api/v1/ingestion/documents", json=_binary_payload(PDF_BYTES), headers=headers
    )
    assert created.status_code == 201, created.text
    document = created.json()

    submitted = client.post(
        f"/api/v1/ingestion/documents/{document['id']}/parse",
        json={},
        headers=headers,
    )
    assert submitted.status_code == 202, submitted.text
    task_id = submitted.json()["task_id"]

    task = client.get(f"/api/v1/ingestion/parse-tasks/{task_id}", headers=headers)
    assert task.status_code == 200
    body = task.json()
    assert body["status"] == "failed"
    assert body["payload"]["error_code"] == "provider_disabled"
    assert body["payload"]["page_type"] == "scan"

    pending = client.get("/api/v1/ingestion/pending", headers=headers)
    assert pending.status_code == 200, pending.text
    page = pending.json()
    assert page["count"] == 1
    item = page["items"][0]
    assert item["payload"]["task_id"] == task_id
    assert item["payload"]["document_id"] == document["id"]
    assert item["payload"]["error_code"] == "provider_disabled"
    assert item["payload"]["page_type"] == "scan"
    assert item["status"] == "pending"

    # Space isolation: another space sees an empty queue.
    other = client.get("/api/v1/ingestion/pending", headers=_headers(uuid4()))
    assert other.status_code == 200
    assert other.json()["count"] == 0


# ----------------------------------------------------- binary parse chain
async def test_disabled_provider_binary_parse_creates_one_pending_item(
    db, config, space_id, store
) -> None:
    confirmations = RecordingConfirmations()
    config.replace_override(space_id, "parse_routing", fake_routing(primary="vision_disabled"))
    pipeline = make_pipeline(
        db,
        config,
        storage=store,
        confirmation_resolver=lambda: confirmations,
    )
    ctx = make_ctx(space_id)
    record, snapshot = await end_to_end_pdf(pipeline, ctx)

    assert snapshot.status == "failed"
    assert snapshot.payload["error_code"] == "provider_disabled"
    assert snapshot.payload["page_type"] == "scan"
    items = confirmations.items()
    assert len(items) == 1
    row = items[0]
    assert row["dedupe_key"] == str(snapshot.id)
    assert set(row["payload"]) == PENDING_PAYLOAD_KEYS
    assert row["payload"]["document_id"] == str(record.id)
    assert row["payload"]["task_id"] == str(snapshot.id)
    assert set(row["payload"]) == PENDING_PAYLOAD_KEYS

    # Reprocessing the terminal task must not enqueue a second row.
    again = await pipeline.process_task(snapshot.id)
    assert again.status == "failed"
    assert len(confirmations.items()) == 1


async def test_missing_confirmation_service_degrades_to_log(
    db, config, space_id, store, caplog
) -> None:
    config.replace_override(space_id, "parse_routing", fake_routing(primary="vision_disabled"))
    pipeline = make_pipeline(db, config, storage=store)
    ctx = make_ctx(space_id)
    caplog.set_level(logging.WARNING)

    _, snapshot = await end_to_end_pdf(pipeline, ctx)

    assert snapshot.status == "failed"
    assert snapshot.payload["error_code"] == "provider_disabled"
    warnings = [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert any("PendingConfirmationService" in record.getMessage() for record in warnings)


async def test_live_false_channel_reports_readable_provider_disabled(
    db, config, space_id, store
) -> None:
    allow_unscrubbed_binary(config, space_id)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        calls.append(request)
        raise AssertionError("live=false 的通道不允许发请求")

    conf = {
        "enabled": True,
        "live": False,
        "base_url": "https://parse.example.invalid/v1",
        "auth_scheme": "none",
        "adapter": "adapters.parse.vision",
        "submit_body_template": {"file_url": "{file_url}", "mime": "{mime}"},
    }
    config.set_override(space_id, "parse_providers", {"vision_cloud": conf})
    config.replace_override(space_id, "parse_routing", fake_routing(primary="vision_cloud"))

    def factory(channel: str, channel_conf: dict) -> HttpJsonParseProvider:
        return HttpJsonParseProvider(
            channel,
            channel_conf,
            transport=httpx.MockTransport(handler),
            environ={},
        )

    pipeline = make_pipeline(db, config, storage=store, http_factory=factory)
    ctx = make_ctx(space_id)
    _, snapshot = await end_to_end_pdf(pipeline, ctx)

    assert snapshot.status == "failed"
    assert snapshot.payload["error_code"] == "provider_disabled"
    assert "not_live" in (snapshot.last_error or "")
    assert "binary_source_unsupported" not in json.dumps(snapshot.payload, ensure_ascii=False)
    assert calls == []


async def test_binary_parse_succeeds_on_live_mock_channel(
    db, config, space_id, store
) -> None:
    mock_vision = MockCloudProvider(channel="mock_vision", external=False)
    routing = {
        "test_profile": {"primary": "mock_vision", "fallback": "text_passthrough"},
        "page_type_overrides": {
            "scan": {"primary": "mock_vision", "fallback": "text_passthrough"},
            "text": {"primary": "text_passthrough"},
        },
    }
    config.replace_override(space_id, "parse_routing", routing)
    pipeline = make_pipeline(
        db,
        config,
        providers={"mock_vision": mock_vision},
        storage=store,
    )
    ctx = make_ctx(space_id)

    record = await create_binary_doc(pipeline, ctx, name="scan.pdf")
    source = SourceRef(
        source_type="document", source_id=str(record.id), sha256=record.sha256
    )
    task = await pipeline.enqueue(ctx, source)
    assert task.channel == "mock_vision"
    assert task.payload["page_type"] == "scan"
    assert task.payload["router_decision"]["page_type_override"] is True
    snapshot = await pipeline.process_task(task.id)

    assert snapshot.status == "succeeded", snapshot.last_error
    assert mock_vision.submit_calls == 1
    submitted = mock_vision.submitted[0]
    assert submitted.text is None
    assert submitted.uri == record.storage_uri
    assert submitted.metadata["page_type"] == "scan"
    assert submitted.metadata["binary"] is True
    assert snapshot.payload["result"]["channel_used"] == "mock_vision"

    # A text document on the same pipeline takes the text override instead.
    text_record = await create_text_doc(pipeline, ctx, "# 文本\n\n正文内容")
    text_task = await pipeline.enqueue(
        ctx,
        SourceRef(
            source_type="document",
            source_id=str(text_record.id),
            sha256=text_record.sha256,
        ),
    )
    assert text_task.channel == LOCAL_TEXT_CHANNEL
    assert text_task.payload["page_type"] == "text"
    text_snapshot = await pipeline.process_task(text_task.id)
    assert text_snapshot.status == "succeeded", text_snapshot.last_error
    assert mock_vision.submit_calls == 1  # the local channel read the text


# --------------------------------------------------------- page_type routing
def test_page_type_overrides_change_the_selected_primary() -> None:
    routing = {
        "textbook": {"primary": "text_cloud", "fallback": None},
        "page_type_overrides": {
            "scan": {"primary": "vision_cloud", "fallback": "text_cloud", "max_pages": 1},
            "text": {"primary": "text_cloud"},
        },
    }

    # No explicit profile: the configured default entry is refined by page type.
    scan = select_route(routing, page_type="scan")
    assert scan.primary == "vision_cloud"
    assert scan.fallback == "text_cloud"
    assert scan.selected == "vision_cloud"
    assert scan.page_type == "scan"
    assert scan.page_type_override is True
    assert "page_type=scan" in scan.reason

    text = select_route(routing, page_type="text")
    assert text.primary == "text_cloud"
    assert text.page_type_override is True

    # No override for photo -> base entry, and the flag stays False.
    photo = select_route(routing, page_type="photo")
    assert photo.primary == "text_cloud"
    assert photo.page_type_override is False

    # An explicit requested profile always wins over the page-type dimension.
    explicit = select_route(routing, requested_profile="textbook", page_type="scan")
    assert explicit.primary == "text_cloud"
    assert explicit.page_type_override is False

    # An override may tighten max_pages; exceeding it selects the fallback.
    limited = select_route(routing, page_type="scan", page_count=5)
    assert limited.page_limit_exceeded is True
    assert limited.selected == "text_cloud"
    assert "page_limit_exceeded" in limited.reason

    # Invalid overrides are ignored instead of raising (hot-update safety).
    broken = {
        "textbook": {"primary": "text_cloud"},
        "page_type_overrides": {"scan": {"primary": 42}, "text": "not-a-dict"},
    }
    fallback = select_route(broken, page_type="scan")
    assert fallback.primary == "text_cloud"
    assert fallback.page_type_override is False


async def test_default_config_makes_zero_provider_requests(
    db, config, space_id, store
) -> None:
    calls: list[str] = []

    def exploding_factory(channel: str, conf: dict):
        calls.append(channel)
        raise AssertionError("默认配置下禁用通道不得实例化网络适配器")

    pipeline = make_pipeline(db, config, storage=store, http_factory=exploding_factory)
    ctx = make_ctx(space_id)

    text_record = await create_text_doc(pipeline, ctx, "默认配置文本解析")
    text_task = await pipeline.enqueue(
        ctx,
        SourceRef(
            source_type="document",
            source_id=str(text_record.id),
            sha256=text_record.sha256,
        ),
    )
    # Default page_type_overrides gives text sources the text channel...
    assert text_task.channel == "cn_doc_parse"
    assert text_task.payload["router_decision"]["page_type_override"] is True
    text_snapshot = await pipeline.process_task(text_task.id)
    assert text_snapshot.status == "succeeded", text_snapshot.last_error
    assert text_snapshot.payload["channel_used"] == LOCAL_TEXT_CHANNEL

    # ...and scan sources the vision channel (both disabled by default).
    _, pdf_snapshot = await end_to_end_pdf(pipeline, ctx, profile=None)
    assert pdf_snapshot.status == "failed"
    assert pdf_snapshot.payload["error_code"] == "provider_disabled"
    assert pdf_snapshot.payload["router_decision"]["primary"] == "general_vl"
    assert pdf_snapshot.payload["router_decision"]["page_type"] == "scan"
    assert calls == []


# ----------------------------------------------- failure → pending (P0-12)
async def test_retry_exhaustion_and_sla_both_enqueue_pending(
    db, config, space_id, store
) -> None:
    allow_unscrubbed_binary(config, space_id)
    confirmations = RecordingConfirmations()

    class Boom:
        channel = "boom"

        def estimate_credits(self, source, channel_conf):  # noqa: ANN001
            return 0.0

        def submit(self, source, channel_conf):  # noqa: ANN001
            raise RuntimeError("provider submit boom")

        def poll(self, external_task_id):  # noqa: ANN001
            raise AssertionError("submit 失败不应进入 poll")

    config.replace_override(space_id, "parse_routing", fake_routing(primary="boom"))
    config.set_override(space_id, "parse_polling", {"max_attempts": 1, "backoff_seconds": [0]})
    pipeline = make_pipeline(
        db,
        config,
        providers={"boom": Boom()},
        storage=store,
        confirmation_resolver=lambda: confirmations,
    )
    ctx = make_ctx(space_id)
    _, failed = await end_to_end_pdf(pipeline, ctx)

    assert failed.status == "failed"
    assert failed.payload["error_code"] == "max_attempts_exceeded"
    rows = confirmations.items()
    assert len(rows) == 1
    assert rows[0]["payload"]["error_code"] == "max_attempts_exceeded"

    # SLA breach on a fresh pipeline/space also lands in the queue.
    confirmations_sla = RecordingConfirmations()
    sla_space = uuid4()
    config.replace_override(sla_space, "parse_routing", fake_routing(primary="never_used"))
    config.set_override(sla_space, "parse_polling", {"max_total_seconds": 0})
    sla_pipeline = make_pipeline(
        db,
        config,
        storage=store,
        confirmation_resolver=lambda: confirmations_sla,
    )
    sla_ctx = make_ctx(sla_space)
    record = await create_text_doc(sla_pipeline, sla_ctx, "SLA 超时测试")
    task = await sla_pipeline.enqueue(
        sla_ctx,
        SourceRef(
            source_type="document", source_id=str(record.id), sha256=record.sha256
        ),
    )
    sla_snapshot = await sla_pipeline.process_task(task.id)
    assert sla_snapshot.status == "failed"
    assert sla_snapshot.payload["error_code"] == "sla_exceeded"
    assert len(confirmations_sla.items()) == 1
    assert confirmations_sla.items()[0]["payload"]["error_code"] == "sla_exceeded"


async def test_sql_pending_queue_dedupes_and_recovers_after_fix(
    db, config, space_id, store
) -> None:
    allow_unscrubbed_binary(config, space_id)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"task_id": "ext-binary-1"})
        return httpx.Response(
            200,
            json={"status": "done", "content": "扫描件解析结果", "confidence": 0.93},
        )

    channel_conf = {
        "enabled": True,
        "live": False,
        "base_url": "https://parse.example.invalid/v1",
        "auth_scheme": "none",
        "adapter": "adapters.parse.vision",
        "submit_body_template": {
            "file_url": "{file_url}",
            "mime": "{mime}",
            "page_type": "{page_type}",
        },
        "response_map": {"external_id": "$.task_id", "status": "$.status", "content": "$.content"},
    }
    config.set_override(space_id, "parse_providers", {"vision_cloud": channel_conf})
    config.replace_override(space_id, "parse_routing", fake_routing(primary="vision_cloud"))

    def factory(channel: str, conf: dict) -> HttpJsonParseProvider:
        return HttpJsonParseProvider(
            channel, conf, transport=httpx.MockTransport(handler), environ={}
        )

    service = SqlPendingConfirmationService(db)
    pipeline = make_pipeline(
        db,
        config,
        storage=store,
        http_factory=factory,
        confirmation_resolver=lambda: service,
    )
    ctx = make_ctx(space_id)
    record, snapshot = await end_to_end_pdf(pipeline, ctx)

    assert snapshot.status == "failed"
    assert snapshot.payload["error_code"] == "provider_disabled"
    assert calls == []  # live=false => readable failure, zero packets
    assert await count_pending(db) == 1

    # Dedupe: another terminal advance must not create a second row.
    await pipeline.process_task(snapshot.id)
    assert await count_pending(db) == 1

    async with db.session() as session:
        row = (
            await session.execute(select(PendingConfirmation))
        ).scalars().first()
    assert row is not None
    assert row.space_id == space_id
    assert row.dedupe_key == str(snapshot.id)
    assert row.payload["document_id"] == str(record.id)
    assert row.payload["task_id"] == str(snapshot.id)
    assert row.payload["error_code"] == "provider_disabled"
    assert row.payload["page_type"] == "scan"
    # platform's kind whitelist may not list parse_failure yet; the shim keeps
    # the row discoverable through the payload marker either way.
    assert row.kind in {"parse_failure", "other"}
    if row.kind == "other":
        assert row.payload["confirmation_kind"] == "parse_failure"

    # Fix the channel (live=true) and retry: same task, now succeeds, no new row.
    config.set_override(space_id, "parse_providers", {"vision_cloud": {"live": True}})
    await pipeline.retry(ctx, snapshot.id)
    recovered = await pipeline.process_task(snapshot.id)

    assert recovered.status == "succeeded", recovered.last_error
    assert recovered.payload["result"]["channel_used"] == "vision_cloud"
    assert calls, "live channel must have sent the submit request"
    body = json.loads(calls[0].content)
    assert body["file_url"] == record.storage_uri
    assert body["page_type"] == "scan"
    assert "content" not in body
    assert await count_pending(db) == 1


# ------------------------------------------------------ cloud adapter guard
def test_http_json_binary_submit_needs_uri_and_honours_live_flag() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"task_id": "ext-9"})

    conf = {
        "enabled": True,
        "live": True,
        "base_url": "https://parse.example.invalid/v1",
        "auth_scheme": "none",
        "submit_body_template": {
            "file_url": "{file_url}",
            "mime": "{mime}",
            "page_type": "{page_type}",
        },
    }
    provider = HttpJsonParseProvider(
        "vision", conf, transport=httpx.MockTransport(handler), environ={}
    )
    binary = ParseSource(
        source_type="document",
        source_id="doc-1",
        name="scan.pdf",
        mime="application/pdf",
        size_bytes=len(PDF_BYTES),
        sha256="a" * 64,
        uri="local://space/scan.pdf",
        text=None,
        page_count=2,
        metadata={"page_type": "scan"},
    )
    assert provider.submit(binary, dict(provider.conf)) == "ext-9"
    assert len(calls) == 1
    body = json.loads(calls[0].content)
    assert body == {
        "file_url": "local://space/scan.pdf",
        "mime": "application/pdf",
        "page_type": "scan",
    }

    # No text and no URI -> refused before any request (existing interlock).
    with pytest.raises(ProviderDisabled) as no_url:
        provider.submit(
            ParseSource(
                source_type="document",
                source_id="doc-2",
                name="scan.pdf",
                mime="application/pdf",
                size_bytes=1,
                sha256="b" * 64,
                text=None,
            ),
            dict(provider.conf),
        )
    assert no_url.value.reason == "binary_source_unsupported"
    assert len(calls) == 1

    # live=false stays a zero-request kill switch, binary sources included.
    off = HttpJsonParseProvider(
        "vision",
        {**conf, "live": False},
        transport=httpx.MockTransport(handler),
        environ={},
    )
    with pytest.raises(ProviderDisabled) as not_live:
        off.submit(binary, dict(off.conf))
    assert not_live.value.reason == "not_live"
    assert len(calls) == 1