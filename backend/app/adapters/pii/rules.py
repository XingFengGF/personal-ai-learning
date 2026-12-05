"""统一的 PII 检测规则表（tutor / platform / ingestion 共用同一份）。

为什么要有这个文件
------------------
2026-12-05 的复核发现 ``tutor/pii.py`` 与 ``platform/pii.py`` 各有一套**互不
相同**的规则：tutor 认银行卡不认姓名，platform 认姓名不认银行卡，两边都
不认学号 / 学校 / 准考证号 / 班级。结果是「同一段文本走导师链路和走平台
链路，脱敏结果不一致」。这里把规则收敛成唯一一份，两个模块改成薄封装。

设计原则
--------
* **有序**：先长后短、先强后弱。18 位身份证必须在 16–19 位银行卡之前；
  手机号必须在 8–12 位学号之前；否则一条身份证会被拆成「学号 + 银行卡」。
* **锚定优先**：学号 / 准考证号这类「纯数字、长度不唯一」的标识，优先要求
  上下文锚点（``学号:`` / ``准考证号:``），只有长度非常明确时才允许裸匹配。
* **宁可漏、不可错**：学校名要求后缀 + 排除「考上/在读」这类动词前缀；日期
  形态的 8 位数字不当作学号。
* **替换值不含数字**：占位符形如 ``[[STUDENT_NO_1]]``，因此后续规则不会在
  已替换的片段里二次命中。
"""

from __future__ import annotations

import re
from typing import Final

# --------------------------------------------------------------------- patterns

#: 18 位大陆身份证（17 位数字 + 数字/X 校验位）。
ID_CARD_RE: Final = re.compile(r"(?<![0-9])[0-9]{17}[0-9Xx](?![0-9])")

#: 16–19 位银行卡。身份证先替换，所以这里不会再吞掉 18 位身份证。
BANK_CARD_RE: Final = re.compile(r"(?<![0-9])[0-9]{16,19}(?![0-9])")

#: 准考证号 / 考生号：带锚点的 12–16 位数字。
ADMISSION_NO_ANCHORED_RE: Final = re.compile(
    r"(?:(?:准考证号?|考生号|考试号)\s*[:：]?\s*)([0-9]{12,16})"
)
#: 裸的 14 位数字——准考证号最常见长度，且与身份证（18）、银行卡（16–19）
#: 都不冲突。
ADMISSION_NO_RE: Final = re.compile(r"(?<![0-9])[0-9]{14}(?![0-9])")

#: 学号 / 学籍号：带锚点的 6–12 位数字。
STUDENT_NO_ANCHORED_RE: Final = re.compile(
    r"(?:(?:学号|学籍号|学生编号)\s*[:：]?\s*)([0-9]{6,12})"
)
#: 无锚点的学号：必须是 ``20`` 开头的 8–12 位数字（真实学号几乎都是入学年份
#: 打头，如 20230145 / 2023014567），且排除日期形态（20240101 / 20241205）。
#: 不能放宽成「任意 8–12 位数字」：那会把「共 12345678 条记录」「价格
#: 87654321」这类普通数字全部误伤（2026-12-05 复核，用户验收项明确要求
#: 「普通 8 位数字不误伤」）。带「学号/学籍号」锚点的走 ANCHORED 规则，
#: 长度放宽到 6–12 位。
STUDENT_NO_RE: Final = re.compile(
    r"(?<![0-9])"
    r"(?!(?:19|20)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])(?![0-9]))"
    r"20[0-9]{6,10}"
    r"(?![0-9])"
)

#: 大陆手机号。
PHONE_RE: Final = re.compile(r"(?<![0-9])1[3-9][0-9]{9}(?![0-9])")

#: 邮箱。
EMAIL_RE: Final = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

#: 带锚点的学校名：``学校是北京大学附属中学`` 只替换真正的校名，保留前缀。
#: 锚点前缀必须覆盖真实语料里的说法（学校是/就读于/就读/在读/毕业于…）：
#: 只要漏掉一个，匹配就会退回到下面的裸规则，而裸规则是贪心捕获，会把
#: 「就读」一起吞进候选名再被误报过滤器整条否决——结果是校名**完全不脱敏**
#: （2026-12-05 复核：「就读北京大学附属中学」曾整条漏掉）。
SCHOOL_ANCHORED_RE: Final = re.compile(
    r"(?:就读于|毕业于|学校名称[:：]?|就读学校[:：]?|学校是|学校在|在读|就读|读于|在)\s*"
    r"([\u4e00-\u9fa5]{2,12}"
    r"(?:大学|学院|中学|小学|附中|实验学校|职业技术学校|职业技术学院))"
)

#: 学校名：2–12 个汉字 + 学校后缀。前缀排除「考上/在读/去了」这类动词，
#: 避免把「我考上了大学」这种句子里的「了大学」误判成学校。
SCHOOL_RE: Final = re.compile(
    r"(?<![在去读考上到进了的])"
    r"([\u4e00-\u9fa5]{2,12}"
    r"(?:大学|学院|中学|小学|附中|实验学校|职业技术学校|职业技术学院))"
)

#: 班级：高一(3)班 / 3年级2班 / 三年级二班。
CLASS_RE: Final = re.compile(
    r"((?:高[一二三]|[0-9]{1,2}年级|[一二三四五六七八九]年级)"
    r"\s*[（(]?\s*[0-9一二三四五六七八九十]{1,2}\s*[)）]?\s*班)"
)

#: 姓名：只在显式标记之后匹配，普通叙述不动。
NAME_RE: Final = re.compile(
    r"(?:我叫|我的名字是|姓名[:：]?|学生姓名[:：]?|联系人[:：]?)\s*"
    r"([\u4e00-\u9fa5]{2,4})"
)

#: 规则表（顺序即执行顺序，不要随意调整）。
#: ``group`` 为 0 表示替换整个匹配；>0 表示只替换该捕获组（保留「学号:」这类
#: 前缀，提示词可读性更好）。
RULES: Final[tuple[tuple[str, re.Pattern[str], int], ...]] = (
    ("ID_CARD", ID_CARD_RE, 0),
    ("BANK_CARD", BANK_CARD_RE, 0),
    ("ADMISSION_NO", ADMISSION_NO_ANCHORED_RE, 1),
    ("ADMISSION_NO", ADMISSION_NO_RE, 0),
    ("STUDENT_NO", STUDENT_NO_ANCHORED_RE, 1),
    ("PHONE", PHONE_RE, 0),
    ("EMAIL", EMAIL_RE, 0),
    ("STUDENT_NO", STUDENT_NO_RE, 0),
    ("SCHOOL", SCHOOL_ANCHORED_RE, 1),
    ("SCHOOL", SCHOOL_RE, 1),
    ("CLASS", CLASS_RE, 1),
    ("NAME", NAME_RE, 1),
)

#: 兼容旧名字：platform 之前用 ``DETECTORS``，tutor 用 ``PATTERNS``。
DETECTORS: Final = RULES

ENTITY_TYPES: Final = tuple(dict.fromkeys(rule[0] for rule in RULES))


#: 学校名误报的动词/代词特征：命中这些就不当作专有名词（「我考上了大学」）。
_SCHOOL_FALSE_POSITIVE_PREFIXES: Final = (
    "我",
    "你",
    "他",
    "她",
    "我们",
    "他们",
    "考上",
    "考入",
    "考进",
    "在读",
    "就读",
    "上了",
    "去了",
    "进了",
    "到了",
    "读了",
    "读",
    "了",
    "这所",
    "那所",
    "学校是",
    "学校在",
    "学校",
    "就读于",
    "毕业于",
)
_SCHOOL_FALSE_POSITIVE_INFIX: Final = ("考上", "考入", "考进", "在读", "就读", "上了", "去了", "进了")


def is_false_positive(entity_type: str, value: str) -> bool:
    """规则命中后的二次过滤，返回 True 表示「这不是真正的 PII」。

    目前只处理学校名：中文里「我考上了大学」这类叙述会命中后缀规则，但显然
    不是专有名词。放在共享模块里，保证 tutor / platform 两条链路行为一致。
    """

    if entity_type != "SCHOOL":
        return False
    name = value.strip()
    if not name:
        return True
    if name.startswith(_SCHOOL_FALSE_POSITIVE_PREFIXES):
        return True
    return any(token in name for token in _SCHOOL_FALSE_POSITIVE_INFIX)


def scrub_with_labels(text: str) -> tuple[str, dict[str, int]]:
    """把文本里的 PII 换成 ``[PII:TYPE]``，返回 (文本, 每类命中次数)。

    适用于不需要「稳定占位符」的场景（导师外发、日志、审计文本）。
    命中次数用于 ``pii_scrub_logs``，**不记录原文**。
    """

    if not text:
        return text, {}

    scrubbed = text
    hits: dict[str, int] = {}
    for entity_type, pattern, group in RULES:
        replaced = 0

        def _replace(match: re.Match[str], _type: str = entity_type) -> str:
            nonlocal replaced
            if group == 0:
                raw = match.group(0)
                if is_false_positive(_type, raw):
                    return raw
                replaced += 1
                return f"[PII:{_type}]"
            raw = match.group(group)
            if not raw or is_false_positive(_type, raw):
                return match.group(0)
            replaced += 1
            start = match.start(group) - match.start(0)
            end = match.end(group) - match.start(0)
            whole = match.group(0)
            return f"{whole[:start]}[PII:{_type}]{whole[end:]}"

        scrubbed = pattern.sub(_replace, scrubbed)
        if replaced:
            hits[entity_type] = hits.get(entity_type, 0) + replaced
    return scrubbed, hits


__all__ = [
    "ADMISSION_NO_ANCHORED_RE",
    "ADMISSION_NO_RE",
    "BANK_CARD_RE",
    "CLASS_RE",
    "DETECTORS",
    "EMAIL_RE",
    "ENTITY_TYPES",
    "ID_CARD_RE",
    "NAME_RE",
    "PHONE_RE",
    "RULES",
    "SCHOOL_RE",
    "STUDENT_NO_ANCHORED_RE",
    "STUDENT_NO_RE",
    "scrub_with_labels",
]