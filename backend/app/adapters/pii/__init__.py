"""PII 规则与脱敏工具（共享实现）。

放在 ``app/adapters/`` 的原因：``app/modules/**`` 之间只能互相 import
``contracts.py``，而 PII 规则是「外部数据出境」相关的实现细节，不属于任何
业务模块的公共契约。模块（tutor / platform / ingestion）import 这里不违反
边界门禁（门禁只限制模块与模块之间）。
"""

from app.adapters.pii.rules import (
    CLASS_RE,
    DETECTORS,
    EMAIL_RE,
    ID_CARD_RE,
    NAME_RE,
    PHONE_RE,
    RULES,
    SCHOOL_RE,
    STUDENT_NO_RE,
    ADMISSION_NO_RE,
    scrub_with_labels,
)

__all__ = [
    "ADMISSION_NO_RE",
    "CLASS_RE",
    "DETECTORS",
    "EMAIL_RE",
    "ID_CARD_RE",
    "NAME_RE",
    "PHONE_RE",
    "RULES",
    "SCHOOL_RE",
    "STUDENT_NO_RE",
    "scrub_with_labels",
]