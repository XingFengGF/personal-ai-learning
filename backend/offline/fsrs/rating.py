"""rating 映射：``attempt_events`` → FSRS rating（项目书 3030–3041，v2.0 保留方案）。

项目书原表（**逐字**）：

============  ==========================================
FSRS rating   本系统触发条件
============  ==========================================
Again (1)     E1 独立答错
Hard (2)      E2 提示后答对 / 耗时异常
Good (3)      E1 独立答对（正常耗时）
Easy (4)      E4 延迟复测通过 或 E5 变式通过
============  ==========================================

本文件把该表补成**可执行、每档有理由码**的映射，并把"表没写、必须自己定"
的部分单独标出来（``UNCERTAIN_*`` 常量 + 文档 §2）。**表没写的部分不是
随手填的默认值，而是显式假设**，任何一条都可能被 PoC 校准曲线否掉。

完整映射（``decide_rating``）：

+----------+----------------------------------------------+--------+----------------------------+
| 证据     | 条件                                         | rating | reason 码                  |
+==========+==============================================+========+============================+
| E1       | 答错                                         | 1      | ``e1_independent_wrong``   |
| E1       | 答对 + 耗时 > 用户 E1 答对中位数×ratio        | 2      | ``e1_independent_slow``    |
| E1       | 答对 + 正常耗时                               | 3      | ``e1_independent_correct`` |
| E2       | 答对（提示后作答）                            | 2      | ``e2_hint_assisted``       |
| E2       | 答错                                         | 1      | ``e2_hint_assisted_wrong`` |
| E3       | 答对（L2/L3/L4 或看过解析，**表未覆盖**）      | 2      | ``e3_guided_correct``      |
| E3       | 答错                                         | 1      | ``e3_guided_wrong``        |
| E4       | 通过（延迟复测）                              | 4      | ``e4_delayed_retest_pass`` |
| E4       | 未通过                                        | 1      | ``e4_delayed_retest_fail`` |
| E5       | 通过（变式/迁移）                             | 4      | ``e5_variant_pass``        |
| E5       | 未通过                                        | 1      | ``e5_variant_fail``        |
| E6       | 默认**排除**（V2 才接入；见 ``--e6-policy``）  | —      | （计入 ``excluded_e6``）   |
+----------+----------------------------------------------+--------+----------------------------+

不确定处（必须在 PoC 校准曲线上验证，破了就按 13.3 回退固定间隔）：

``UNCERTAIN_E3``
    E3（引导/讲解后作答）在 v2.0 表里没有对应档。本书 4.2 明确 E3
    "不计入独立掌握"，所以不能进 Good/Easy。这里映射 **Hard(2)**：
    "在辅助下完成一次回忆"，既不把辅助作答包装成独立掌握，也避免把
    "答对了"记成 Again（Again 会无谓压缩间隔）。**若校准显示 E3 桶的
    实际通过率低于 Again 桶，说明该档应改判 Again。**

``UNCERTAIN_WRONG_ANY_EVIDENCE``
    表里只写了"E1 独立答错 → Again"，E2/E3/E4/E5 答错没有写。这里统一
    记为 Again(1)：FSRS 的 Again 语义是"这次没回忆起来"，与"在哪种辅助
    等级下没回忆起来"无关；错答一律不得升级为 Hard/Good。

``UNCERTAIN_SLOW_THRESHOLD``
    "耗时异常"没有阈值。默认取**同一用户 E1/E4/E5 答对耗时的中位数 × 2.0**；
    该用户可用样本 < 5 条时退回全体中位数；全体也不足 5 条时**不做耗时
    降级**（宁可不降级，也不拿 3 条样本的中位数当标准）。阈值可通过
    ``--slow-ratio`` 调整，实际用的中位数会写进报告 JSON。

``UNCERTAIN_RETEST``
    ``is_retest=True`` 本身不改变 rating（表里没有依据），但会：(a) 在序列
    构造时按会话窗口合并（避免"答错→立刻重做"被算成两次独立回忆）；
    (b) 在输出 JSON 里单独统计，供 V2 决定是否单独建模。

``UNCERTAIN_E6``
    E6（项目/实践成果）是 V2 才接入的证据，且不是单题回忆，不属于卡片
    调度。默认**排除**，不计入校准与训练，只统计条数。
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Final, Iterable

from .records import AttemptRow, RatingMappingError, RatedAttempt

__all__ = [
    "EVIDENCE_TYPES",
    "HINT_LEVELS_REQUIRING_E3",
    "RATING_REASONS",
    "SLOW_MIN_SAMPLES",
    "SLOW_RATIO_DEFAULT",
    "SLOW_THRESHOLD_FALLBACK",
    "SLOW_DOWNGRADE_REASONS",
    "SlowProfile",
    "decide_rating",
    "map_attempts",
    "rating_table",
    "slow_profile_for",
]

#: ``attempt_events.evidence_type`` 的全部合法值（项目书 4.2）。
EVIDENCE_TYPES: Final[tuple[str, ...]] = ("E1", "E2", "E3", "E4", "E5", "E6")

#: 生产侧强制约束：``hint_level_used ∈ {L2,L3,L4}`` ⇒ ``evidence_type = E3``。
HINT_LEVELS_REQUIRING_E3: Final[tuple[str, ...]] = ("L2", "L3", "L4")

#: 耗时异常的默认倍数（项目书未给阈值）。
SLOW_RATIO_DEFAULT: Final[float] = 2.0

#: 计算用户耗时中位数所需的最少样本数。
SLOW_MIN_SAMPLES: Final[int] = 5

#: 全体样本不足时的兜底：不做耗时降级（返回 ``None`` 阈值）。
SLOW_THRESHOLD_FALLBACK: Final[float | None] = None

#: 参与耗时基线统计的证据类型：都要求"无提示独立作答"。
_SLOW_REFERENCE_EVIDENCE: Final[tuple[str, ...]] = ("E1", "E4", "E5")

_E6_POLICIES: Final[tuple[str, ...]] = ("exclude", "good")

#: 答错时的 reason 码。**必须与 ``rating_table()`` 逐字一致**：这张表会写进
#: ``fsrs_params.json``，如果代码里用 ``f"{evidence}_wrong"`` 之类的临时拼接，
#: 导出的映射表和实际映射就会漂移（PoC 报告将无法自证）。
RATING_REASONS: Final[dict[str, dict[bool, str]]] = {
    "E1": {False: "e1_independent_wrong", True: "e1_independent_correct"},
    "E2": {False: "e2_hint_assisted_wrong", True: "e2_hint_assisted"},
    "E3": {False: "e3_guided_wrong", True: "e3_guided_correct"},
    "E4": {False: "e4_delayed_retest_fail", True: "e4_delayed_retest_pass"},
    "E5": {False: "e5_variant_fail", True: "e5_variant_pass"},
    "E6": {False: "e6_opt_in_wrong", True: "e6_opt_in_correct"},
}

#: 被判成 Hard 的"降级"原因（用于 ``map_attempts`` 审计计数）。
SLOW_DOWNGRADE_REASONS: Final[tuple[str, ...]] = (
    "e1_independent_slow",
    "e1_but_hinted_downgraded",
)


@dataclass(frozen=True, slots=True)
class SlowProfile:
    """耗时异常判定的参考阈值（毫秒）。"""

    ratio: float
    per_user_ms: dict[str, float]
    global_ms: float | None
    sample_count: int

    def threshold_for(self, user_id: str) -> float | None:
        if user_id in self.per_user_ms:
            return self.per_user_ms[user_id]
        return self.global_ms

    def is_slow(self, attempt: AttemptRow) -> bool:
        """该次作答是否"耗时异常"；缺 ``duration_ms`` 时一律不慢。"""

        if attempt.duration_ms is None:
            return False
        threshold = self.threshold_for(attempt.user_id)
        if threshold is None:
            return False
        return float(attempt.duration_ms) > threshold


def slow_profile_for(
    attempts: Iterable[AttemptRow],
    *,
    ratio: float = SLOW_RATIO_DEFAULT,
    min_samples: int = SLOW_MIN_SAMPLES,
) -> SlowProfile:
    """从数据本身估"正常耗时"基线：每用户中位数 × ``ratio``。

    参考样本 = 独立作答且答对且有 ``duration_ms`` 的 E1/E4/E5（E2/E3 的
    耗时受提示影响，不能当基线）。用户样本 < ``min_samples`` 时用全体
    中位数；全体也不足则阈值 ``None``（不降级）。
    """

    if ratio <= 0:
        raise RatingMappingError(f"slow ratio 必须 > 0，收到 {ratio!r}")

    per_user: dict[str, list[float]] = {}
    every: list[float] = []
    for attempt in attempts:
        try:
            evidence = attempt.evidence
        except RatingMappingError:
            continue
        if evidence not in _SLOW_REFERENCE_EVIDENCE:
            continue
        if not attempt.is_correct or attempt.duration_ms is None:
            continue
        value = float(attempt.duration_ms)
        if value <= 0:
            continue
        per_user.setdefault(attempt.user_id, []).append(value)
        every.append(value)

    global_ms: float | None = None
    if len(every) >= min_samples:
        global_ms = float(median(every)) * ratio

    thresholds: dict[str, float] = {}
    for user_id, values in per_user.items():
        if len(values) >= min_samples:
            thresholds[user_id] = float(median(values)) * ratio

    return SlowProfile(
        ratio=float(ratio),
        per_user_ms=thresholds,
        global_ms=global_ms,
        sample_count=len(every),
    )


def _normalize_hint(value: object) -> str:
    text = str(value or "L0").strip().upper()
    return text if text in ("L0", "L1", "L2", "L3", "L4") else "L0"


def decide_rating(
    attempt: AttemptRow,
    *,
    slow: SlowProfile | None = None,
    e6_policy: str = "exclude",
) -> RatedAttempt | None:
    """把一次作答映射成 FSRS rating；``E6`` 在 ``exclude`` 下返回 ``None``。

    未知 ``evidence_type`` 抛 ``RatingMappingError``（外部数据必须显式清洗，
    不能静默丢弃——静默丢弃会让"数据量够不够"的判断失真）。
    """

    if e6_policy not in _E6_POLICIES:
        raise RatingMappingError(
            f"e6_policy 只能是 {_E6_POLICIES}，收到 {e6_policy!r}"
        )

    evidence = attempt.evidence
    hint = _normalize_hint(attempt.hint_level_used)
    reasons = RATING_REASONS[evidence]

    if evidence == "E6":
        if e6_policy == "exclude":
            return None
        rating = 3 if attempt.is_correct else 1
        return RatedAttempt(attempt, rating, reasons[attempt.is_correct])

    if not attempt.is_correct:
        return RatedAttempt(attempt, 1, reasons[False])

    if evidence == "E1":
        # 生产侧不可能出现 L2+ 的 E1（EvidenceEventStore 已强制 E3）；外部
        # 数据若绕开该校验，按"辅助下完成"降级，不冒充独立作答。
        if hint in HINT_LEVELS_REQUIRING_E3:
            return RatedAttempt(attempt, 2, "e1_but_hinted_downgraded")
        if slow is not None and slow.is_slow(attempt):
            return RatedAttempt(attempt, 2, "e1_independent_slow")
        return RatedAttempt(attempt, 3, reasons[True])

    if evidence == "E2":
        return RatedAttempt(attempt, 2, reasons[True])

    if evidence == "E3":
        # 表未覆盖：辅助下完成 → Hard，见模块 docstring 的 UNCERTAIN_E3。
        return RatedAttempt(attempt, 2, reasons[True])

    if evidence == "E4":
        return RatedAttempt(attempt, 4, reasons[True])

    # E5
    return RatedAttempt(attempt, 4, reasons[True])


def map_attempts(
    attempts: Iterable[AttemptRow],
    *,
    slow: SlowProfile | None = None,
    e6_policy: str = "exclude",
) -> tuple[list[RatedAttempt], dict[str, int]]:
    """批量映射，返回 ``(rated, stats)``；``stats`` 用于审计映射覆盖率。"""

    rated: list[RatedAttempt] = []
    stats = {
        "input_rows": 0,
        "rated_rows": 0,
        "excluded_e6": 0,
        "retest_rows": 0,
        "slow_downgraded": 0,
    }
    for attempt in attempts:
        stats["input_rows"] += 1
        decision = decide_rating(attempt, slow=slow, e6_policy=e6_policy)
        if decision is None:
            stats["excluded_e6"] += 1
            continue
        rated.append(decision)
        stats["rated_rows"] += 1
        if attempt.is_retest:
            stats["retest_rows"] += 1
        if decision.reason in SLOW_DOWNGRADE_REASONS:
            stats["slow_downgraded"] += 1
    return rated, stats


def rating_table() -> list[dict[str, object]]:
    """机器可读的映射表（写进 PoC 报告，避免文档与代码漂移）。

    与 ``decide_rating`` 使用同一组 ``RATING_REASONS`` 常量；E1「辅助降级」
    与 E6「按对错接入」两条是实现层补充，单独列出。
    """

    return [
        {"evidence": "E1", "condition": "wrong", "rating": 1, "reason": RATING_REASONS["E1"][False]},
        {"evidence": "E1", "condition": "correct+slow", "rating": 2, "reason": "e1_independent_slow"},
        {"evidence": "E1", "condition": "correct", "rating": 3, "reason": RATING_REASONS["E1"][True]},
        {"evidence": "E1", "condition": "correct+hinted(L2+)", "rating": 2, "reason": "e1_but_hinted_downgraded"},
        {"evidence": "E2", "condition": "correct", "rating": 2, "reason": RATING_REASONS["E2"][True]},
        {"evidence": "E2", "condition": "wrong", "rating": 1, "reason": RATING_REASONS["E2"][False]},
        {"evidence": "E3", "condition": "correct", "rating": 2, "reason": RATING_REASONS["E3"][True]},
        {"evidence": "E3", "condition": "wrong", "rating": 1, "reason": RATING_REASONS["E3"][False]},
        {"evidence": "E4", "condition": "pass", "rating": 4, "reason": RATING_REASONS["E4"][True]},
        {"evidence": "E4", "condition": "fail", "rating": 1, "reason": RATING_REASONS["E4"][False]},
        {"evidence": "E5", "condition": "pass", "rating": 4, "reason": RATING_REASONS["E5"][True]},
        {"evidence": "E5", "condition": "fail", "rating": 1, "reason": RATING_REASONS["E5"][False]},
        {"evidence": "E6", "condition": "excluded(默认)", "rating": None, "reason": "e6_out_of_scope"},
        {"evidence": "E6", "condition": "correct(--e6-policy=good)", "rating": 3, "reason": RATING_REASONS["E6"][True]},
        {"evidence": "E6", "condition": "wrong(--e6-policy=good)", "rating": 1, "reason": RATING_REASONS["E6"][False]},
    ]