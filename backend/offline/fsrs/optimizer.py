"""参数拟合：``fsrs-optimizer``（懒加载，带 torch）优先，纯 Python 兜底。

两条路径，边界很硬：

``fsrs-optimizer``（PyPI 包名 ``fsrs-optimizer``，import 名 ``fsrs_optimizer``，
依赖 ``torch`` / ``pandas`` / ``numpy``）
    唯一允许碰 torch 的一环，**只在本模块被显式调用时**才 import（``importlib``
    懒加载）。不在模块顶层 import，所以 ``python -m offline.fsrs.cli --help``
    和隔离测试都不会触发 torch 导入。

``builtin``（本包 ``builtin.py``）
    无依赖的坐标下降拟合，只用于 PoC 演示与 CI 可跑性验证。它**不是**
    ``fsrs-optimizer`` 的等价替代：没有正则、没有批量梯度、没有交叉验证，
    小样本上会过拟合。任何写进生产参数的结论必须来自 ``fsrs-optimizer``。

缺依赖时的行为（这是产品行为，不是异常）：

* ``fit(mode="optimizer")`` → 抛 ``OptimizerUnavailable``，CLI 打印安装提示并
  以退出码 2 结束；
* ``fit(mode="auto")`` → 打印提示后回落 ``builtin``，JSON 里
  ``source="builtin-coordinate-descent"`` 且 ``notes`` 明确写"未使用
  fsrs-optimizer"；
* ``fit(mode="none")`` → 直接用 FSRS-4.5 默认参数（``--dry-run`` 用这个）。
"""

from __future__ import annotations

import importlib
import importlib.util
import math
from dataclasses import dataclass, field
from typing import Any, Final, Sequence

from . import calibration
from .builtin import DEFAULT_PARAMS, PARAM_COUNT, replay_sequences
from .records import RatingMappingError, ReviewSequence

__all__ = [
    "FitResult",
    "INSTALL_HINT",
    "OptimizerUnavailable",
    "fit",
    "fit_builtin",
    "fit_with_fsrs_optimizer",
    "fsrs_optimizer_status",
    "OPTIMIZER_PACKAGES",
]

#: 可选拟合器：包名 → import 名。``fsrs`` 是 py-fsrs（无 torch，供调度/影子
#: 运行），``fsrs-optimizer`` 才是拟合器（带 torch）。两个都尝试，按需。
OPTIMIZER_PACKAGES: Final[tuple[tuple[str, str], ...]] = (
    ("fsrs-optimizer", "fsrs_optimizer"),
    ("fsrs", "fsrs"),
)

INSTALL_HINT: Final[str] = (
    "缺少 fsrs-optimizer（依赖 torch）。该依赖只能装在离线环境，"
    "不得进入生产镜像：\n"
    "  cd backend\n"
    "  python -m venv .venv-offline\n"
    "  .venv-offline/bin/python -m pip install -r requirements-offline.txt   "
    "# Windows: .venv-offline\\Scripts\\python -m pip install -r requirements-offline.txt\n"
    "或直接装：pip install fsrs-optimizer torch\n"
    "若只想验证流程（不拟合、不出生产参数）：加 --dry-run。"
)

#: 参数边界（FSRS-4.5 的物理含义约束，避免坐标下降跑出无意义值）。
_BOUNDS: Final[tuple[tuple[float, float], ...]] = (
    (0.01, 100.0),  # w0 S0(Again)
    (0.01, 100.0),  # w1 S0(Hard)
    (0.01, 100.0),  # w2 S0(Good)
    (0.01, 100.0),  # w3 S0(Easy)
    (0.01, 20.0),  # w4 D0 base
    (0.0, 5.0),  # w5 D0 scale
    (0.0, 5.0),  # w6 difficulty delta
    (0.0, 1.0),  # w7 difficulty mean reversion
    (0.0, 20.0),  # w8 growth base
    (0.0, 5.0),  # w9 growth stability decay
    (0.0, 5.0),  # w10 growth retrievability slope
    (0.01, 50.0),  # w11 lapse base
    (0.0, 10.0),  # w12 lapse difficulty power
    (0.0, 5.0),  # w13 lapse stability power
    (0.0, 5.0),  # w14 lapse retrievability slope
    (0.0, 1.0),  # w15 hard penalty
    (1.0, 5.0),  # w16 easy bonus
)

#: 坐标下降的探测倍数（乘在"当前值"上），从粗到细。
_PROBES: Final[tuple[float, ...]] = (1.4, 1.15, 0.87, 0.7)


class OptimizerUnavailable(RuntimeError):
    """``fsrs-optimizer`` 未安装或调用失败（离线环境应显式区分这两种）。"""


@dataclass(frozen=True, slots=True)
class FitResult:
    params: tuple[float, ...]
    source: str
    fitted: bool
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "fitted": self.fitted,
            "params": [round(value, 6) for value in self.params],
            "detail": dict(self.detail),
        }


# ------------------------------------------------------------------ 依赖探测
def fsrs_optimizer_status() -> dict[str, Any]:
    """探测 ``fsrs_optimizer`` / ``fsrs`` 是否可导入（不实际导入重型子模块）。

    注意两个包的职责**不能混为一谈**：

    * ``fsrs_optimizer``（依赖 torch）是**拟合器**，缺了它就不能产出生产参数；
    * ``fsrs``（py-fsrs，无 torch）是**调度/影子运行**库，装了它并不能拟合。

    所以 ``available`` 只表示"拟合器可用"；装了 py-fsrs 但没装 optimizer 时
    ``available=False``、``any_available=True``，CLI 的报错才不会误导用户
    "缺 fsrs"（其实缺的是 fsrs-optimizer）。
    """

    found: dict[str, Any] = {
        "available": False,
        "optimizer_available": False,
        "scheduler_available": False,
        "any_available": False,
        "modules": {},
        "install_hint": INSTALL_HINT,
    }
    for package, module_name in OPTIMIZER_PACKAGES:
        try:
            spec = importlib.util.find_spec(module_name)
        except (ImportError, ValueError):
            spec = None
        kind = "optimizer" if module_name == "fsrs_optimizer" else "scheduler"
        present = spec is not None
        found["modules"][module_name] = {
            "package": package,
            "kind": kind,
            "found": present,
        }
        if present:
            found["any_available"] = True
            if kind == "optimizer":
                found["optimizer_available"] = True
    found["available"] = found["optimizer_available"]
    return found


def _import_optimizer_class() -> tuple[type, Any, str]:
    try:
        module = importlib.import_module("fsrs_optimizer")
    except ImportError as exc:
        status = fsrs_optimizer_status()
        scheduler_only = status["scheduler_available"] and not status["optimizer_available"]
        extra = (
            "\n检测到 py-fsrs（fsrs）已安装，但**拟合器** fsrs-optimizer 缺失；"
            "py-fsrs 只能做调度/影子运行，不能拟合参数。"
            if scheduler_only
            else ""
        )
        raise OptimizerUnavailable(
            f"import fsrs_optimizer 失败：{exc}{extra}\n{INSTALL_HINT}"
        ) from exc

    optimizer_cls = getattr(module, "Optimizer", None) or getattr(
        module, "FSRSOptimizer", None
    )
    if optimizer_cls is None:
        raise OptimizerUnavailable(
            "fsrs_optimizer 里找不到 Optimizer/FSRSOptimizer 类；"
            f"已安装版本的公开成员：{[n for n in dir(module) if not n.startswith('_')][:20]}\n"
            f"{INSTALL_HINT}"
        )
    version = str(getattr(module, "__version__", "unknown"))
    return optimizer_cls, module, version


def _sequences_to_frame(sequences: Sequence[ReviewSequence]) -> Any:
    """构造 ``fsrs-optimizer`` 需要的 DataFrame（列名与其文档一致）。

    ``pandas`` 是 ``fsrs-optimizer`` 的间接依赖；这里才 import，保持懒加载。
    """

    pandas = importlib.import_module("pandas")
    rows = [
        {
            "card_id": record.card_id,
            "rating": record.rating,
            "review_time": record.review_time,
        }
        for sequence in sequences
        for record in sequence.records
    ]
    frame = pandas.DataFrame(rows)
    if frame.empty:
        raise OptimizerUnavailable("没有可拟合的记录")
    return frame


def fit_with_fsrs_optimizer(
    sequences: Sequence[ReviewSequence],
) -> FitResult:
    """用 ``fsrs-optimizer`` 拟合；任何失败都转成 ``OptimizerUnavailable``。"""

    optimizer_cls, module, version = _import_optimizer_class()
    frame = _sequences_to_frame(sequences)

    try:
        optimizer = optimizer_cls()
        if hasattr(optimizer, "define_parameters"):
            optimizer.define_parameters()
        if not hasattr(optimizer, "train"):
            raise OptimizerUnavailable("fsrs_optimizer.Optimizer 没有 train() 方法")
        optimizer.train(frame)
        raw_params = getattr(optimizer, "parameters", None)
        if raw_params is None and hasattr(optimizer, "w"):
            raw_params = getattr(optimizer, "w")
        params = tuple(float(value) for value in raw_params)  # type: ignore[union-attr]
    except OptimizerUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - 第三方 API 不稳定，统一降级
        raise OptimizerUnavailable(
            f"fsrs-optimizer 训练失败：{type(exc).__name__}: {exc}\n{INSTALL_HINT}"
        ) from exc

    if len(params) not in (17, 19):
        raise OptimizerUnavailable(
            f"fsrs-optimizer 返回了 {len(params)} 个参数，本 PoC 只支持 FSRS-4.5(17)/FSRS-5(19)"
        )
    if len(params) == 19:
        # FSRS-5 前 17 个权重与 4.5 语义一致；末尾两个是 S_MIN / 衰减项，
        # 本 PoC 的状态机没有对应位置，显式丢弃并记录。
        dropped = params[17:]
        params = params[:17]
    else:
        dropped = ()

    return FitResult(
        params=params,
        source="fsrs-optimizer",
        fitted=True,
        detail={
            "package": "fsrs-optimizer",
            "module": module.__name__,
            "version": version,
            "reviews": int(frame.shape[0]),
            "dropped_tail_params": [round(value, 6) for value in dropped],
        },
    )


# --------------------------------------------------------------- 兜底拟合
def _subsample(
    sequences: Sequence[ReviewSequence], max_reviews: int
) -> tuple[list[ReviewSequence], int]:
    """按卡片等距抽样，控制坐标下降的规模（确定性，可复现）。"""

    total = sum(len(sequence) for sequence in sequences)
    if total <= max_reviews or not sequences:
        return list(sequences), total
    step = max(1, math.ceil(len(sequences) / max(1, max_reviews // 2)))
    kept = list(sequences)[::step]
    return kept, sum(len(sequence) for sequence in kept)


def _apply_bounds(params: Sequence[float]) -> list[float]:
    return [
        max(lower, min(upper, float(value)))
        for value, (lower, upper) in zip(params, _BOUNDS)
    ]


def fit_builtin(
    sequences: Sequence[ReviewSequence],
    *,
    passes: int = 2,
    min_reviews: int = 50,
    max_reviews: int = 20000,
    seed_params: Sequence[float] | None = None,
) -> FitResult:
    """纯 Python 坐标下降拟合（无 torch / numpy）。

    目标函数是训练集上的平均二元交叉熵（与 FSRS 官方损失同口径，少了正则）。
    每一步在"当前值 × 探测倍数"上试改一个权重，只接受严格变好的改动。
    """

    if passes < 1:
        raise RatingMappingError(f"passes 必须 >= 1，收到 {passes!r}")

    working, used_reviews = _subsample(sequences, max_reviews)
    observations = replay_sequences(working, seed_params)
    if len(observations) < min_reviews:
        return FitResult(
            params=tuple(DEFAULT_PARAMS if seed_params is None else seed_params),
            source="builtin-default",
            fitted=False,
            detail={
                "reason": "insufficient_reviews",
                "observations": len(observations),
                "min_reviews": min_reviews,
                "reviews_considered": used_reviews,
            },
        )

    best = _apply_bounds(DEFAULT_PARAMS if seed_params is None else seed_params)
    best_loss = calibration.log_loss(replay_sequences(working, best))
    baseline_loss = best_loss
    evaluations = 1

    for _ in range(passes):
        improved_in_pass = False
        for index in range(PARAM_COUNT):
            for probe in _PROBES:
                trial = list(best)
                candidate = best[index] * probe
                lower, upper = _BOUNDS[index]
                trial[index] = max(lower, min(upper, candidate))
                if trial[index] == best[index]:
                    continue
                loss = calibration.log_loss(replay_sequences(working, trial))
                evaluations += 1
                if loss < best_loss - 1e-9:
                    best, best_loss = trial, loss
                    improved_in_pass = True
        if not improved_in_pass:
            break

    return FitResult(
        params=tuple(best),
        source="builtin-coordinate-descent",
        fitted=True,
        detail={
            "observations": len(observations),
            "reviews_considered": used_reviews,
            "cards": len(working),
            "loss_before": round(baseline_loss, 6),
            "loss_after": round(best_loss, 6),
            "evaluations": evaluations,
            "passes": passes,
            "note": "纯 Python 兜底拟合，非 fsrs-optimizer 等价物，仅供 PoC 演示",
        },
    )


def fit(
    sequences: Sequence[ReviewSequence],
    *,
    mode: str = "auto",
    passes: int = 2,
    allow_builtin: bool = True,
) -> FitResult:
    """按 ``mode`` 选择拟合器。

    ``mode``：``optimizer``（必须装 fsrs-optimizer）/ ``builtin`` / ``none`` /
    ``auto``（先 optimizer，失败回落 builtin）。
    """

    if mode not in ("auto", "optimizer", "builtin", "none"):
        raise RatingMappingError(
            f"fit mode 只能是 auto/optimizer/builtin/none，收到 {mode!r}"
        )

    if mode == "none":
        return FitResult(
            params=tuple(DEFAULT_PARAMS),
            source="builtin-default",
            fitted=False,
            detail={"reason": "fit_disabled", "note": "未拟合，使用 FSRS-4.5 默认参数"},
        )

    if mode == "builtin":
        return fit_builtin(sequences, passes=passes)

    if mode == "optimizer":
        return fit_with_fsrs_optimizer(sequences)

    # auto
    try:
        return fit_with_fsrs_optimizer(sequences)
    except OptimizerUnavailable as exc:
        if not allow_builtin:
            raise
        fallback = fit_builtin(sequences, passes=passes)
        detail = dict(fallback.detail)
        detail["fallback_reason"] = str(exc).splitlines()[0]
        return FitResult(
            params=fallback.params,
            source=fallback.source,
            fitted=fallback.fitted,
            detail=detail,
        )