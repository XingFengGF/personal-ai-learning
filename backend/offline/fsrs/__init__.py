"""FSRS 离线 PoC（项目书 6.2.4 / 13.3）。

本包**不**是生产调度器：``app/modules/planning/scheduler.py`` 的
``scheduler_poc.enabled=true`` 仍然 fail-closed，FSRS 不参与真实 ``due_at``。

模块划分：

===========================  ==================================================
``records``                  纯数据结构（AttemptRow / ReviewRecord / Observation）
``rating``                   项目书 3030–3041 的 rating 映射（E1–E6 → 1–4）
``dataset``                  CSV / JSONL 载入 + 序列构造、排序、去重
``export``                   ``attempt_events`` → CSV/JSONL（只读 SQLite）
``builtin``                  纯 Python FSRS-4.5（无 numpy/torch，供离线评估与兜底）
``calibration``              分箱校准曲线、ECE / MCE、单调性检查
``baseline``                 固定间隔基线的 log loss / Brier 对比
``optimizer``                ``fsrs-optimizer`` 懒加载拟合 + 纯 Python 兜底拟合
``params``                   参数 JSON 的结构定义、校验与原子写
``pipeline``                 端到端编排（不落库，只写 JSON/CSV）
``cli``                      ``python -m offline.fsrs.cli``
===========================  ==================================================

导入本包不会触发任何重依赖导入：``torch`` / ``fsrs`` / ``fsrs_optimizer``
全部在 ``optimizer`` 里用 ``importlib`` 懒加载。
"""

from __future__ import annotations

__version__ = "0.1.0-poc"

__all__ = [
    "__version__",
]