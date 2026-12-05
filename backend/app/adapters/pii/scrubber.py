"""PII 脱敏的共享门面：``scrub(text) -> ScrubOutcome(text, hits)``。

为什么放 ``app/adapters/``
--------------------------
``app/modules/**`` 之间只允许互相 import ``contracts.py``（``scripts/
check_boundaries.py::CrossModuleImportRule``），而 PII 规则是「数据出境前
处理」的实现细节，不属于任何业务模块的公共契约；``app/adapters/`` 是唯一
允许放外部协议/工具实现的层。三个模块 import 这里都不违反边界门禁。

职责划分
--------
* :mod:`app.adapters.pii.rules` —— **唯一一份规则表**（正则、顺序、误报过滤）。
* 本文件 —— 只做门面：把规则表包装成稳定的返回值类型 ``ScrubOutcome``，
  让调用方拿到 ``text`` + **每类命中次数**（``hits``），而不需要知道规则表
  内部有几条正则、顺序如何。

``hits`` 的 key 就是规则名（``ID_CARD`` / ``BANK_CARD`` / ``ADMISSION_NO`` /
``STUDENT_NO`` / ``PHONE`` / ``EMAIL`` / ``SCHOOL`` / ``CLASS`` / ``NAME``），
可以直接作为「命中规则名」写进审计（``pii_scrub_logs`` 目前只有
``entity_count``，规则名分列需要迁移，列为 V2）。**任何情况下都不返回原文
与原始实体的映射**：占位符文本一旦生成，原文即被丢弃。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.adapters.pii.rules import (
    ENTITY_TYPES,
    RULES,
    is_false_positive,
    scrub_with_labels,
)

__all__ = ["ENTITY_TYPES", "RULES", "ScrubOutcome", "is_false_positive", "scrub"]


@dataclass(frozen=True, slots=True)
class ScrubOutcome:
    """一次脱敏的结果：脱敏后文本 + 每类规则命中次数（不含原文）。"""

    text: str
    hits: dict[str, int] = field(default_factory=dict)

    @property
    def pii_found(self) -> bool:
        """是否有任何规则命中。"""

        return bool(self.hits)

    @property
    def entity_count(self) -> int:
        """命中实体总数（= 各类次数之和），用于 ``pii_scrub_logs``。"""

        return sum(self.hits.values())

    @property
    def rule_names(self) -> tuple[str, ...]:
        """命中的规则名（排序后，便于日志与断言稳定）。"""

        return tuple(sorted(self.hits))


def scrub(text: str) -> ScrubOutcome:
    """把 ``text`` 里的 PII 换成 ``[PII:TYPE]``，并返回每类命中次数。

    空输入返回空结果（不抛异常），调用方无需先判空。
    """

    if not text:
        return ScrubOutcome(text=text, hits={})
    scrubbed, hits = scrub_with_labels(text)
    return ScrubOutcome(text=scrubbed, hits=dict(hits))