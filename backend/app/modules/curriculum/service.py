"""Curriculum service: topic -> outline -> knowledge graph -> study path.

This module owns no learning engine. Mastery estimation, selection, spacing
and tutoring all live elsewhere; curriculum only converts an unfamiliar topic
into nodes and prerequisite edges the rest of the system already understands.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Sequence
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select

from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.llm import LLMClient, Message, TaskType
from app.kernel.db.database import Database
from app.kernel.errors import Conflict, NotFound, ServiceNotFound, ValidationFailed
from app.modules.curriculum.models import (
    CurriculumJob,
    CurriculumOutline,
    CurriculumTopic,
)
from app.modules.curriculum.prompts import PROMPT_VERSION, build_outline_messages
from app.modules.curriculum.schemas import (
    MaterializeResponse,
    Outline,
    OutlineResponse,
    PathNode,
    PathResponse,
    TopicCreateRequest,
    TopicListResponse,
    TopicResponse,
)
from app.modules.curriculum.validation import OutlineInvalid, validate_outline
from app.modules.knowledge.contracts import (
    KnowledgeGraphWriter,
    NewKnowledgeEdge,
    NewKnowledgeNode,
)
from app.modules.knowledge.contracts import dependency_depth, learning_path

logger = logging.getLogger(__name__)

MAX_GENERATE_ATTEMPTS = 2
RAW_EXCERPT = 400


def _strip_fences(text: str) -> str:
    """Remove a surrounding json fence when the model adds one anyway."""

    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


class CurriculumService:
    """Owns curriculum topics; delegates all graph work to ``knowledge``."""

    def __init__(self, db: Database, services: object | None = None) -> None:
        self._db = db
        self._services = services

    # ------------------------------------------------------------------ topics
    async def create_topic(
        self, ctx: RequestContext, req: TopicCreateRequest
    ) -> TopicResponse:
        space_id = self._require_space(ctx)
        topic = CurriculumTopic(
            id=uuid4(),
            space_id=space_id,
            created_by=ctx.user_id,
            title=req.title.strip(),
            stage_tag=req.stage_tag,
            subject=req.subject,
            goal=req.goal,
            status="draft",
            graph_version=0,
        )
        async with self._db.session() as session:
            session.add(topic)
            await session.commit()
            await session.refresh(topic)
            return TopicResponse.model_validate(topic)

    async def list_topics(self, ctx: RequestContext) -> TopicListResponse:
        space_id = self._require_space(ctx)
        async with self._db.session() as session:
            rows = (
                await session.scalars(
                    select(CurriculumTopic)
                    .where(CurriculumTopic.space_id == space_id)
                    .order_by(CurriculumTopic.created_at.desc())
                )
            ).all()
        return TopicListResponse(
            items=[TopicResponse.model_validate(row) for row in rows],
            total=len(rows),
        )

    async def get_topic(self, ctx: RequestContext, topic_id: UUID) -> TopicResponse:
        topic = await self._load_topic(ctx, topic_id)
        return TopicResponse.model_validate(topic)

    async def delete_topic(self, ctx: RequestContext, topic_id: UUID) -> None:
        space_id = self._require_space(ctx)
        async with self._db.session() as session:
            topic = await session.scalar(
                select(CurriculumTopic).where(
                    CurriculumTopic.id == topic_id,
                    CurriculumTopic.space_id == space_id,
                )
            )
            if topic is None:
                raise NotFound("curriculum_topic_not_found", "学习主题不存在")
            await session.execute(
                delete(CurriculumJob).where(CurriculumJob.topic_id == topic_id)
            )
            await session.execute(
                delete(CurriculumOutline).where(CurriculumOutline.topic_id == topic_id)
            )
            version = topic.graph_version
            await session.delete(topic)
            await session.commit()

        # Materialised nodes are ordinary graph rows; drop them too or they
        # outlive the topic and pollute later learning paths.
        if version > 0:
            try:
                await self._writer().delete_by_source(ctx, f"curriculum:{topic_id}")
            except Exception:  # noqa: BLE001 - the topic row is already gone
                logger.exception("删除课程图谱节点失败 topic=%s", topic_id)

    # ---------------------------------------------------------------- generate
    async def generate_outline(
        self, ctx: RequestContext, topic_id: UUID
    ) -> OutlineResponse:
        topic = await self._load_topic(ctx, topic_id)
        llm = self._llm_client()
        job_id = await self._open_job(topic_id)
        raw = ""
        try:
            outline, raw, model = await self._ask_model(llm, ctx, topic)
            validate_outline(outline)
            response = await self._store_outline(topic, outline, model)
            await self._close_job(job_id, "done")
            return response
        except OutlineInvalid as exc:
            await self._fail_topic(topic, str(exc))
            await self._close_job(job_id, "failed", str(exc))
            raise ValidationFailed(
                code="invalid_outline",
                message="模型产出的大纲不可用",
                details={"reasons": exc.reasons, "raw_excerpt": raw[:RAW_EXCERPT]},
            ) from exc
        except ValidationFailed as exc:
            # ``_ask_model`` raises this when the model output stays unparseable
            # after the retry. Record the failure before propagating, otherwise
            # the topic stays ``draft`` and the job stays ``running`` forever.
            await self._fail_topic(topic, str(exc))
            await self._close_job(job_id, "failed", str(exc))
            raise
        except Exception as exc:  # noqa: BLE001 - degrade instead of 500
            logger.exception("大纲生成失败")
            await self._fail_topic(topic, str(exc))
            await self._close_job(job_id, "failed", str(exc))
            raise ValidationFailed(
                code="outline_generation_failed",
                message="大纲生成失败，请重试",
                details={"reason": str(exc)[:RAW_EXCERPT]},
            ) from exc

    # ------------------------------------------------------------- materialize
    async def materialize(
        self, ctx: RequestContext, topic_id: UUID
    ) -> MaterializeResponse:
        topic = await self._load_topic(ctx, topic_id)
        outline = await self._latest_outline(topic_id)
        if outline is None:
            raise Conflict("outline_missing", "请先生成大纲")
        writer = self._writer()
        parsed = Outline.model_validate(outline.payload)

        specs = [
            NewKnowledgeNode(
                stage_tag=topic.stage_tag,
                subject=topic.subject,
                code=node.code,
                name=node.name,
                summary=node.summary or None,
                difficulty=node.difficulty,
                source_ref=f"curriculum:{topic.id}",
            )
            for node in parsed.nodes
        ]
        node_ids = await writer.upsert_nodes(ctx, specs)
        by_code = {node.code: node_ids[i] for i, node in enumerate(parsed.nodes)}
        edges = [
            NewKnowledgeEdge(from_node_id=by_code[prereq], to_node_id=by_code[node.code])
            for node in parsed.nodes
            for prereq in node.prereqs
            if prereq in by_code and node.code in by_code
        ]
        edges_written = await writer.upsert_prerequisite_edges(ctx, edges)

        async with self._db.session() as session:
            row = await session.get(CurriculumTopic, topic_id)
            if row is not None:
                row.status = "ready"
                row.error = None
                row.graph_version = (row.graph_version or 0) + 1
                await session.commit()
                version = row.graph_version
            else:  # pragma: no cover - deleted concurrently
                version = 0
        return MaterializeResponse(
            topic_id=topic_id,
            nodes_written=len(node_ids),
            edges_written=edges_written,
            graph_version=version,
        )

    # ------------------------------------------------------------ study path
    async def learning_path(
        self,
        ctx: RequestContext,
        topic_id: UUID,
        target_codes: Sequence[str] | None = None,
    ) -> PathResponse:
        topic = await self._load_topic(ctx, topic_id)
        outline = await self._latest_outline(topic_id)
        if outline is None:
            raise Conflict("outline_missing", "请先生成大纲")
        parsed = Outline.model_validate(outline.payload)
        codes = [node.code for node in parsed.nodes]
        targets = list(target_codes) if target_codes else list(codes)
        edges = [
            (prereq, node.code) for node in parsed.nodes for prereq in node.prereqs
        ]
        ordered = learning_path(targets, codes, edges)
        depth = dependency_depth(codes, edges) if codes else {}
        lookup = {node.code: node for node in parsed.nodes}
        nodes = [
            PathNode(
                code=code,
                name=lookup[code].name,
                difficulty=lookup[code].difficulty,
                depth=depth.get(code, 0),
            )
            for code in ordered
            if code in lookup
        ]
        return PathResponse(
            topic_id=topic.id,
            ordered_codes=list(ordered),
            nodes=nodes,
            total=len(nodes),
        )

    # --------------------------------------------------------------- internals
    def _require_space(self, ctx: RequestContext) -> UUID:
        if ctx.space_id is None:
            raise ValidationFailed("space_required", "缺少 space 上下文")
        return ctx.space_id

    async def _load_topic(
        self, ctx: RequestContext, topic_id: UUID
    ) -> CurriculumTopic:
        space_id = self._require_space(ctx)
        async with self._db.session() as session:
            topic = await session.scalar(
                select(CurriculumTopic).where(
                    CurriculumTopic.id == topic_id,
                    CurriculumTopic.space_id == space_id,
                )
            )
        if topic is None:
            raise NotFound("curriculum_topic_not_found", "学习主题不存在")
        return topic

    async def _latest_outline(self, topic_id: UUID) -> CurriculumOutline | None:
        async with self._db.session() as session:
            return await session.scalar(
                select(CurriculumOutline)
                .where(CurriculumOutline.topic_id == topic_id)
                .order_by(CurriculumOutline.version.desc())
                .limit(1)
            )

    async def _ask_model(
        self, llm: LLMClient, ctx: RequestContext, topic: CurriculumTopic
    ) -> tuple[Outline, str, str | None]:
        messages = [
            Message(role=item["role"], content=item["content"])
            for item in build_outline_messages(
                title=topic.title,
                stage_tag=topic.stage_tag,
                subject=topic.subject,
                goal=topic.goal,
            )
        ]
        last_raw = ""
        last_error: Exception | None = None
        for attempt in range(1, MAX_GENERATE_ATTEMPTS + 1):
            response = await llm.chat(
                ctx, messages, task_type=TaskType.QUESTION_GEN, temperature=0.2
            )
            last_raw = response.content or ""
            try:
                payload = json.loads(_strip_fences(last_raw))
                return Outline.model_validate(payload), last_raw, response.model
            except Exception as exc:  # noqa: BLE001 - retry once then fail
                last_error = exc
                logger.warning("大纲第 %s 次解析失败：%s", attempt, exc)
        raise ValidationFailed(
            code="outline_unparseable",
            message="模型输出不是合法大纲 JSON",
            details={"raw_excerpt": last_raw[:RAW_EXCERPT]},
        ) from last_error

    async def _store_outline(
        self, topic: CurriculumTopic, outline: Outline, model: str | None
    ) -> OutlineResponse:
        async with self._db.session() as session:
            current = await session.scalar(
                select(func.max(CurriculumOutline.version)).where(
                    CurriculumOutline.topic_id == topic.id
                )
            )
            version = int(current or 0) + 1
            row = CurriculumOutline(
                id=uuid4(),
                topic_id=topic.id,
                version=version,
                payload=outline.model_dump(),
                model=model,
                prompt_version=PROMPT_VERSION,
            )
            session.add(row)
            stored = await session.get(CurriculumTopic, topic.id)
            if stored is not None:
                stored.status = "ready"
                stored.error = None
            await session.commit()
            await session.refresh(row)
            return OutlineResponse(
                topic_id=topic.id,
                version=row.version,
                title=outline.title,
                nodes=outline.nodes,
                model=row.model,
                prompt_version=row.prompt_version,
                created_at=row.created_at,
            )

    async def _fail_topic(self, topic: CurriculumTopic, error: str) -> None:
        async with self._db.session() as session:
            row = await session.get(CurriculumTopic, topic.id)
            if row is not None:
                row.status = "failed"
                row.error = error[:1000]
                await session.commit()

    async def _open_job(self, topic_id: UUID) -> UUID:
        async with self._db.session() as session:
            job = CurriculumJob(
                id=uuid4(),
                topic_id=topic_id,
                status="running",
                attempts=1,
                started_at=datetime.now(timezone.utc),
            )
            session.add(job)
            await session.commit()
            return job.id

    async def _close_job(
        self, job_id: UUID, status: str, error: str | None = None
    ) -> None:
        async with self._db.session() as session:
            job = await session.get(CurriculumJob, job_id)
            if job is None:
                return
            job.status = status
            job.last_error = error[:1000] if error else None
            job.finished_at = datetime.now(timezone.utc)
            await session.commit()

    def _llm_client(self) -> LLMClient:
        services = self._services
        if services is None:
            raise ServiceNotFound(message="LLMClient 未注册")
        client = services.get(LLMClient, requester="curriculum")
        if client is None:  # pragma: no cover - registry raises first
            raise ServiceNotFound(message="LLMClient 未注册")
        return client

    def _writer(self) -> KnowledgeGraphWriter:
        services = self._services
        if services is None:
            raise ServiceNotFound(message="KnowledgeGraphWriter 未注册")
        writer = services.get(KnowledgeGraphWriter, requester="curriculum")
        if writer is None:  # pragma: no cover
            raise ServiceNotFound(message="KnowledgeGraphWriter 未注册")
        return writer
