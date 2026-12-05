"""PII 规则统一 + 二进制外发硬闸门（2026-12-05 改造的回归测试）。

背景（``docs/audits/backend-core.md`` §7-P1-4 / CONTRACTS §13）：``tutor`` 与
``platform`` 曾经各有一套**互不相同**的 PII 规则（tutor 认银行卡不认姓名、
platform 认姓名不认银行卡），两边都缺学号 / 学校 / 准考证号 / 班级。结果是
同一段文本走导师链路与走平台链路脱敏结果不一致，且扫描件/照片（二进制）在
本地无法脱敏时会被原样交给外部解析通道。本文件锁死下面四条：

1. **规则覆盖面**：学号 / 学校 / 准考证号 / 班级各一个正例 + 一个反例；
   日期、小数、普通 8 位数字不误伤（宁可漏、不可错）。
2. **顺序正确**：18 位身份证先于银行卡、先于学号，不会被拆成「学号 + 银行卡」。
3. **两入口一致**：``platform.RegexPiiScrubber`` 与 ``tutor.ConservativePiiScrubber``
   对同一输入命中的**实体类型集合 / pii_found / 数量**一致（占位符格式允许不同：
   平台用 ``[[TYPE_n]]`` 便于同进程还原，导师用 ``[PII:TYPE]`` 不保留映射）。
4. **二进制闸门**：``pii_policy.allow_unscrubbed_binary`` 默认 false ⇒ 外部通道
   收到二进制时任务失败（``pii_binary_unscrubbed``）且 ``provider.submit`` 一次
   都不调用；显式开启 ⇒ 放行，但 payload 必须留下 ``scrubbed=False`` 的审计痕迹。

设计取舍（不在本轮修，记录在此以免被"优化"掉）：

* ``ConservativePiiScrubber.restore()`` 仍是 **no-op**：导师链路按设计不保留
  明文映射（``pii_scrub_logs`` 只存计数，映射表只存 ``sha256(type:value)``），
  跨进程还原必须走用户侧导出。platform 的 ``restore`` 只能在**同一进程**内
  还原，因为明文只存在于该进程内存。
* ``pii_scrub_logs`` 目前只有 ``entity_count`` + ``policy`` 两列，没有"命中了哪
  几条规则"的列；本测试只断言计数与 policy，规则名可从
  ``app.adapters.pii.rules.scrub_with_labels()`` 的返回值直接取得（返回
  ``{规则名: 次数}``，不含原文）。

全部用例离线：SQLite 临时库 + 对象存储 ``tmp_path`` + 进程内假通道。
"""

from __future__ import annotations

import logging
import re
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.adapters.parse import (
    ParsePollResult,
    ParseProviderRegistry,
    ParseSource,
    ProviderDisabled,
)
from app.adapters.pii.rules import ENTITY_TYPES, RULES, scrub_with_labels
from app.adapters.pii.scrubber import ScrubOutcome, scrub
from app.kernel.config.registry import ConfigRegistry
from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.document import SourceRef
from app.modules.ingestion.models import PiiScrubLog
from app.modules.ingestion.pipeline import DocumentPipeline
from app.modules.ingestion.storage import LocalObjectStorage
from app.modules.platform.pii import RegexPiiScrubber
from app.modules.tutor.pii import ConservativePiiScrubber

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"

#: platform 的稳定占位符：``[[TYPE_n]]``。
PLATFORM_PLACEHOLDER_RE = re.compile(r"\[\[([A-Z_]+)_[0-9]+\]\]")

#: 一条"什么都有"的文本：姓名 + 学号 + 学校 + 班级 + 手机 + 邮箱 + 身份证。
MIXED_TEXT = (
    "我叫王小明，学号：20230145，就读北京大学附属中学，高三(3)班，"
    "手机 13812345678，邮箱 wang.xm@example.com，身份证 110101199003078888"
)
MIXED_TYPES = {"NAME", "STUDENT_NO", "SCHOOL", "CLASS", "PHONE", "EMAIL", "ID_CARD"}


def make_ctx(space_id: UUID | None = None) -> RequestContext:
    return RequestContext(
        user_id=uuid4(),
        space_id=space_id or uuid4(),
        role="owner",
        request_id="pii-test",
        trace_id="pii-test",
    )


def platform_types(text: str) -> set[str]:
    """从 platform 的 ``[[TYPE_n]]`` 占位符里还原命中的实体类型集合。"""

    return set(PLATFORM_PLACEHOLDER_RE.findall(text))


# --------------------------------------------------------------- 规则表结构
def test_shared_scrubber_facade_is_the_one_api_callers_use() -> None:
    """``app/adapters/pii/scrubber.py`` 是共享门面：``scrub(text) -> ScrubOutcome``。"""

    outcome = scrub(MIXED_TEXT)
    assert isinstance(outcome, ScrubOutcome)
    expected_text, expected_hits = scrub_with_labels(MIXED_TEXT)
    assert outcome.text == expected_text
    assert outcome.hits == expected_hits
    assert set(outcome.hits) == MIXED_TYPES
    assert outcome.pii_found is True
    assert outcome.entity_count == sum(outcome.hits.values()) == 7
    assert outcome.rule_names == tuple(sorted(expected_hits))

    empty = scrub("")
    assert empty.text == ""
    assert empty.hits == {}
    assert empty.pii_found is False
    assert empty.entity_count == 0


def test_rule_table_is_ordered_id_card_then_bank_card_then_student_no() -> None:
    """规则顺序是行为契约：身份证必须在银行卡与学号之前。"""

    labels = [label for label, _pattern, _group in RULES]
    assert labels.index("ID_CARD") < labels.index("BANK_CARD")
    assert labels.index("BANK_CARD") < labels.index("ADMISSION_NO")
    assert labels.index("ID_CARD") < labels.index("STUDENT_NO")
    # 无锚点的 8–12 位学号规则排在手机号之后：否则 11 位手机号会被先当学号。
    bare_student_no = next(
        index
        for index, (label, _pattern, group) in enumerate(RULES)
        if label == "STUDENT_NO" and group == 0
    )
    assert bare_student_no > labels.index("PHONE")
    assert labels[-1] == "NAME"  # 姓名只在显式标记之后，最后跑
    # 规则名即 pii_scrub_logs 未来要记录的「命中规则名」。
    assert set(labels) <= set(ENTITY_TYPES)
    assert {"ID_CARD", "BANK_CARD", "ADMISSION_NO", "STUDENT_NO", "PHONE", "EMAIL",
            "SCHOOL", "CLASS", "NAME"} == set(ENTITY_TYPES)


def test_hits_are_rule_name_counts_and_never_contain_plaintext() -> None:
    _text, hits = scrub_with_labels(MIXED_TEXT)
    assert set(hits) == MIXED_TYPES
    assert all(isinstance(count, int) and count >= 1 for count in hits.values())
    # hits 的 key 只会是规则名，不会出现原文里的数字/汉字实体。
    for key in hits:
        assert key.isupper()
        assert "110101199003078888" not in key


# ------------------------------------------------------------------- 学号
def test_student_no_masked_when_anchored() -> None:
    scrubbed, hits = scrub_with_labels("学号：20230145")
    assert hits == {"STUDENT_NO": 1}
    assert scrubbed == "学号：[PII:STUDENT_NO]"  # 锚点保留，提示词仍可读
    assert "20230145" not in scrubbed

    scrubbed, hits = scrub_with_labels("学籍号 202301456789")
    assert hits == {"STUDENT_NO": 1}
    assert "202301456789" not in scrubbed


def test_student_no_masked_when_20xx_shaped_without_anchor() -> None:
    for raw in ("20230145", "2023014567"):
        scrubbed, hits = scrub_with_labels(raw)
        assert hits == {"STUDENT_NO": 1}, (raw, scrubbed, hits)
        assert scrubbed == "[PII:STUDENT_NO]"


def test_student_no_does_not_misfire_on_dates_decimals_or_plain_numbers() -> None:
    """反例：普通 8 位数字 / 小数 / 年份 / 日期都不是学号。"""

    for raw in (
        "2024-12-05",
        "2024年",
        "3.14159",
        "20240101",  # 日期形态的 8 位数字
        "共 12345678 条记录",  # 普通 8 位数字（无锚点、非 20 前缀）
        "编号 87654321",
        "版本 1.2024.1234",
    ):
        scrubbed, hits = scrub_with_labels(raw)
        assert hits == {}, (raw, scrubbed, hits)
        assert scrubbed == raw


# --------------------------------------------------------------- 准考证号
def test_admission_no_masked_when_anchored() -> None:
    scrubbed, hits = scrub_with_labels("准考证号：20240101123456")
    assert hits == {"ADMISSION_NO": 1}
    assert scrubbed == "准考证号：[PII:ADMISSION_NO]"
    assert "20240101123456" not in scrubbed

    scrubbed, hits = scrub_with_labels("考生号 12345678901234")
    assert hits == {"ADMISSION_NO": 1}
    assert "12345678901234" not in scrubbed


def test_admission_no_masked_as_bare_14_digits() -> None:
    # 14 位既不是身份证（18）也不是银行卡（16–19），所以裸串也认。
    scrubbed, hits = scrub_with_labels("20240101123456")
    assert hits == {"ADMISSION_NO": 1}
    assert scrubbed == "[PII:ADMISSION_NO]"


def test_admission_no_does_not_misfire_on_other_lengths() -> None:
    for raw in ("1234567890123", "2024-12-05", "20240101", "3.14159"):
        scrubbed, hits = scrub_with_labels(raw)
        assert "ADMISSION_NO" not in hits, (raw, scrubbed, hits)


# ------------------------------------------------------------------- 学校
def test_school_masked_by_suffix_dictionary() -> None:
    scrubbed, hits = scrub_with_labels("我在北京大学附属中学读书")
    assert hits == {"SCHOOL": 1}
    assert scrubbed == "我在[PII:SCHOOL]读书"
    assert "北京大学" not in scrubbed

    scrubbed, hits = scrub_with_labels("学校是中国人民大学")
    assert hits == {"SCHOOL": 1}
    assert "中国人民大学" not in scrubbed

    scrubbed, hits = scrub_with_labels("某某实验学校")
    assert hits == {"SCHOOL": 1}


def test_school_does_not_misfire_on_verb_phrases() -> None:
    """反例：「我考上了大学」是叙述，不是校名。"""

    for raw in ("我考上了大学", "他考进了职业技术学院", "这所学校很大"):
        scrubbed, hits = scrub_with_labels(raw)
        assert "SCHOOL" not in hits, (raw, scrubbed, hits)
        assert scrubbed == raw


# ------------------------------------------------------------------- 班级
def test_class_masked_for_configured_shapes() -> None:
    for raw in ("高三(3)班", "高二（12）班", "3年级2班", "三年级二班", "高一1班"):
        scrubbed, hits = scrub_with_labels(raw)
        assert hits == {"CLASS": 1}, (raw, scrubbed, hits)
        assert scrubbed == "[PII:CLASS]"


def test_class_does_not_misfire_on_plain_wording() -> None:
    for raw in ("我们班有 40 人", "2024-12-05", "高一是关键的一年", "明天开班仪式"):
        scrubbed, hits = scrub_with_labels(raw)
        assert "CLASS" not in hits, (raw, scrubbed, hits)


# ------------------------------------------------- 18 位身份证不被拆开
def test_id_card_is_not_split_into_student_no_and_bank_card() -> None:
    scrubbed, hits = scrub_with_labels("身份证 110101199003078888")
    assert hits == {"ID_CARD": 1}
    assert scrubbed == "身份证 [PII:ID_CARD]"
    assert "110101199003078888" not in scrubbed

    # 一张 19 位银行卡也不能被当成「学号 + 银行卡」两段。
    scrubbed, hits = scrub_with_labels("银行卡 6222021234567890123")
    assert hits == {"BANK_CARD": 1}
    assert scrubbed == "银行卡 [PII:BANK_CARD]"


def test_placeholders_do_not_retrigger_later_rules() -> None:
    text = "身份证 110101199003078888 银行卡 6222021234567890123 手机 13812345678"
    scrubbed, hits = scrub_with_labels(text)
    assert hits == {"ID_CARD": 1, "BANK_CARD": 1, "PHONE": 1}
    assert scrubbed.count("[PII:") == 3


# ------------------------------------------------------------------- 姓名
def test_name_only_after_explicit_marker() -> None:
    scrubbed, hits = scrub_with_labels("学生姓名: 李四")
    assert hits == {"NAME": 1}
    assert scrubbed == "学生姓名: [PII:NAME]"

    plain, hits = scrub_with_labels("王小明同学明天交作业")
    assert hits == {}
    assert plain == "王小明同学明天交作业"


# ------------------------------------------------------- 两套入口的一致性
def test_tutor_and_platform_agree_on_the_same_text() -> None:
    """同一段多实体文本，两条链路的检测结果必须一致（占位符格式可不同）。"""

    ctx = make_ctx()
    platform = RegexPiiScrubber().scrub(ctx, MIXED_TEXT)
    tutor = ConservativePiiScrubber().scrub(ctx, MIXED_TEXT)
    _scrubbed, expected_hits = scrub_with_labels(MIXED_TEXT)

    assert set(expected_hits) == MIXED_TYPES
    assert platform_types(platform.text) == MIXED_TYPES
    # tutor 的占位符是 [PII:TYPE]，直接比对标签集合。
    tutor_types = set(re.findall(r"\[PII:([A-Z_]+)\]", tutor.text))
    assert tutor_types == MIXED_TYPES

    assert tutor.pii_found is True
    assert platform.pii_found is True
    # 所有实体互不相同 ⇒ 总数 = 去重数，两边计数相同。
    assert tutor.mapping_count == platform.mapping_count == sum(expected_hits.values())
    assert tutor.mapping_count == 7

    # 明文一律不进占位符文本。
    for secret in ("20230145", "北京大学附属中学", "高三(3)班", "13812345678",
                   "wang.xm@example.com", "110101199003078888", "王小明"):
        assert secret not in tutor.text
        assert secret not in platform.text


def test_both_entry_points_mask_duplicates_but_count_them_differently() -> None:
    """重复实体：两边都全量打码，但 platform 记「去重后占位符数」、tutor 记「总替换数」。

    这是两套占位符策略的必然差异（platform 同一实体复用同一占位符以保证提示词
    连贯），**不是检测差异**；真正需要一致的是「命中哪些类型」，已在上一个用例锁定。
    """

    text = "手机 13812345678，备用 13812345678"
    ctx = make_ctx()
    platform = RegexPiiScrubber().scrub(ctx, text)
    tutor = ConservativePiiScrubber().scrub(ctx, text)

    assert platform_types(platform.text) == {"PHONE"}
    assert set(re.findall(r"\[PII:([A-Z_]+)\]", tutor.text)) == {"PHONE"}
    assert "13812345678" not in platform.text
    assert "13812345678" not in tutor.text
    assert platform.mapping_count == 1  # 同一号码复用 [[PHONE_1]]
    assert tutor.mapping_count == 2  # 两次替换


def test_restore_is_a_noop_for_the_tutor_fallback() -> None:
    """导师链路的 restore 是 no-op：不保留映射是有意为之（见模块 docstring）。"""

    ctx = make_ctx()
    scrubber = ConservativePiiScrubber()
    scrubbed = scrubber.scrub(ctx, "手机 13812345678")
    assert scrubbed.text == "手机 [PII:PHONE]"
    assert scrubber.restore(ctx, scrubbed.text) == scrubbed.text  # 不还原
    assert scrubber.restore(ctx, "手机 13812345678") == "手机 13812345678"

    # platform 的 restore 只在本进程有效（明文只在本进程内存里）。
    platform = RegexPiiScrubber()
    outcome = platform.scrub(ctx, "手机 13812345678")
    assert outcome.text == "手机 [[PHONE_1]]"
    assert platform.restore(ctx, outcome.text) == "手机 13812345678"
    # 表里只有 sha256(type:value) + 占位符，绝不会持久化明文。
    rows = platform.drain_placeholder_rows(ctx.space_id)
    assert rows and all("13812345678" not in str(row) for row in rows)


# ------------------------------------------------------------- 二进制外发闸门
class MockCloudProvider:
    """进程内外部通道替身：记录 submit 次数，证明闸门是否真的拦在调用之前。"""

    def __init__(self, channel: str, *, external: bool) -> None:
        self.channel = channel
        self.external = external
        self.submit_calls = 0
        self.submitted: list[ParseSource] = []

    def estimate_credits(
        self, source: ParseSource, channel_conf: dict[str, Any]
    ) -> float:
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
                        "content": "云端解析出的正文",
                        "page_no": 1,
                        "source_bbox": [0.0, 0.0, 10.0, 10.0],
                    }
                ],
                "page_count": 1,
            },
            confidence=0.9,
            cost_credits=0.0,
        )


@pytest.fixture
def config() -> ConfigRegistry:
    return ConfigRegistry()


@pytest.fixture
def store(tmp_path) -> LocalObjectStorage:
    return LocalObjectStorage(tmp_path / "objects")


def make_pipeline(
    db,
    config: ConfigRegistry,
    *,
    provider: MockCloudProvider,
    storage: LocalObjectStorage,
    scrubber: Any | None = None,
) -> DocumentPipeline:
    def http_factory(channel: str, conf: dict) -> Any:
        raise AssertionError("测试通道已注入，不应实例化网络适配器")

    registry = ParseProviderRegistry(config, http_provider_factory=http_factory)
    return DocumentPipeline(
        db,
        config,
        provider_registry=registry,
        provider_overrides={provider.channel: provider},
        scrubber=scrubber,
        storage=storage,
    )


async def run_document(
    pipeline: DocumentPipeline,
    ctx: RequestContext,
    *,
    name: str,
    mime: str,
    content: bytes,
    page_type: str,
):
    record = await pipeline.create_document(
        ctx,
        name=name,
        mime=mime,
        content=content,
        storage_uri=None,
        metadata={},
    )
    assert record.metadata["page_type"] == page_type
    source = SourceRef(
        source_type="document", source_id=str(record.id), sha256=record.sha256
    )
    task = await pipeline.enqueue(ctx, source)
    return record, await pipeline.process_task(task.id)


def binary_routing(channel: str) -> dict[str, Any]:
    return {
        "test_profile": {"primary": channel},
        "page_type_overrides": {"scan": {"primary": channel}},
    }


def text_routing(channel: str) -> dict[str, Any]:
    return {
        "test_profile": {"primary": channel},
        "page_type_overrides": {"text": {"primary": channel}},
    }


async def test_binary_egress_is_rejected_by_default(db, config, store) -> None:
    """默认 ``allow_unscrubbed_binary=false``：二进制外发在 submit 之前被拒。"""

    space_id = uuid4()
    config.replace_override(space_id, "parse_routing", binary_routing("mock_vision"))
    provider = MockCloudProvider("mock_vision", external=True)
    pipeline = make_pipeline(db, config, provider=provider, storage=store)
    ctx = make_ctx(space_id)

    _record, snapshot = await run_document(
        pipeline, ctx, name="scan.pdf", mime="application/pdf", content=PDF_BYTES,
        page_type="scan",
    )

    assert snapshot.status == "failed"
    assert snapshot.payload["error_code"] == "pii_binary_unscrubbed"
    assert "allow_unscrubbed_binary" in str(snapshot.payload["error"])
    # 闸门拦在调用之前：一次外部 submit 都没有发生。
    assert provider.submit_calls == 0
    assert provider.submitted == []
    # 拒绝路径不写入「已放行」的审计字段。
    assert "binary_egress" not in (snapshot.payload or {})
    assert "pii" not in (snapshot.payload or {})


async def test_binary_egress_allowed_only_with_explicit_policy(
    db, config, store, caplog
) -> None:
    """显式开启后放行，但 payload 必须留下 ``scrubbed=False`` 的审计痕迹 + 告警日志。"""

    space_id = uuid4()
    config.replace_override(space_id, "parse_routing", binary_routing("mock_vision"))
    config.set_override(
        space_id,
        "pii_policy",
        {
            "allow_external_raw": False,
            "scrub_required": True,
            "allow_unscrubbed_binary": True,
        },
    )
    provider = MockCloudProvider("mock_vision", external=True)
    pipeline = make_pipeline(db, config, provider=provider, storage=store)
    ctx = make_ctx(space_id)

    with caplog.at_level(logging.WARNING, logger="app.modules.ingestion.pipeline"):
        record, snapshot = await run_document(
            pipeline, ctx, name="scan.pdf", mime="application/pdf", content=PDF_BYTES,
            page_type="scan",
        )

    assert snapshot.status == "succeeded", snapshot.last_error
    assert provider.submit_calls == 1
    assert provider.submitted[0].text is None  # 原始字节，未经本地脱敏
    payload = snapshot.payload or {}
    assert payload["pii"]["scrubbed"] is False
    assert payload["pii"]["binary"] is True
    assert payload["pii"]["policy"] == "allow_unscrubbed_binary"
    assert payload["binary_egress"]["gate"] == "external_egress"
    assert payload["binary_egress"]["storage_uri"] == record.storage_uri

    # 放行不能是静默的：必须有 WARNING 级日志，且带 document id 便于追查。
    warnings = [
        item
        for item in caplog.records
        if item.levelno == logging.WARNING
        and "allow_unscrubbed_binary" in item.getMessage()
    ]
    assert warnings, [item.getMessage() for item in caplog.records]
    message = warnings[0].getMessage()
    assert str(record.id) in message
    assert "application/pdf" in message


async def test_binary_egress_rejection_does_not_log_the_allow_warning(
    db, config, store, caplog
) -> None:
    """拒绝路径只报错、不打「已放行」告警，避免审计日志噪音。"""

    space_id = uuid4()
    config.replace_override(space_id, "parse_routing", binary_routing("mock_vision"))
    provider = MockCloudProvider("mock_vision", external=True)
    pipeline = make_pipeline(db, config, provider=provider, storage=store)
    ctx = make_ctx(space_id)

    with caplog.at_level(logging.WARNING, logger="app.modules.ingestion.pipeline"):
        _record, snapshot = await run_document(
            pipeline, ctx, name="scan.pdf", mime="application/pdf", content=PDF_BYTES,
            page_type="scan",
        )

    assert snapshot.payload["error_code"] == "pii_binary_unscrubbed"
    assert not [
        item
        for item in caplog.records
        if "allow_unscrubbed_binary" in item.getMessage()
        and item.levelno == logging.WARNING
    ]


async def test_external_text_is_scrubbed_before_submit_and_logged_by_count(
    db, config, store
) -> None:
    """文本外发：适配器拿到的是脱敏文本；日志只记计数与 policy，不记原文。"""

    space_id = uuid4()
    config.replace_override(space_id, "parse_routing", text_routing("mock_text"))
    provider = MockCloudProvider("mock_text", external=True)
    pipeline = make_pipeline(
        db,
        config,
        provider=provider,
        storage=store,
        scrubber=ConservativePiiScrubber(),
    )
    ctx = make_ctx(space_id)
    body = "学号：20230145 就读北京大学附属中学 高三(3)班 手机 13812345678"

    record, snapshot = await run_document(
        pipeline, ctx, name="doc.md", mime="text/markdown",
        content=body.encode("utf-8"), page_type="text",
    )

    assert snapshot.status == "succeeded", snapshot.last_error
    assert provider.submit_calls == 1
    sent = provider.submitted[0].text
    assert sent is not None
    for secret in ("20230145", "北京大学附属中学", "高三(3)班", "13812345678"):
        assert secret not in sent, (secret, sent)
    assert "[PII:STUDENT_NO]" in sent
    assert "[PII:SCHOOL]" in sent
    assert "[PII:CLASS]" in sent
    assert "[PII:PHONE]" in sent

    async with db.session() as session:
        rows = list(
            (
                await session.execute(
                    select(PiiScrubLog).where(PiiScrubLog.space_id == space_id)
                )
            ).scalars()
        )
    assert len(rows) == 1
    row = rows[0]
    assert row.document_id == record.id
    assert row.entity_count == 4  # 学号 + 学校 + 班级 + 手机
    assert row.policy == "scrub_required"
    # 表结构决定它只能记计数：没有任何列能装下原文。
    columns = set(PiiScrubLog.__table__.columns.keys())
    assert {"entity_count", "policy"} <= columns
    assert not {"text", "raw", "plaintext", "content"} & columns
    assert "13812345678" not in str(row.__dict__)