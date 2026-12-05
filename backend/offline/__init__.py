"""离线 PoC 命名空间（FSRS 等）：只在离线脚本 / 离线测试里 import。

目录约定（硬隔离，项目书 6.2.4 / 13.3 / 1831–1835）：

* ``backend/offline/**`` —— 离线批处理与回测。**允许** ``torch`` / ``fsrs``。
* ``backend/app/**``     —— 生产链路。**禁止** ``torch`` / ``fsrs``；
  由 ``backend/tests/offline/test_fsrs_poc.py`` 的 AST 扫描断言。

依赖清单位于 ``backend/requirements-offline.txt``，刻意**不写进**
``pyproject.toml``：``uv sync --frozen --no-dev``（生产镜像的唯一安装入口）
按 ``uv.lock`` 安装，因此永远不会把 ``torch`` / ``fsrs`` 带进生产镜像。

``app/**`` 与 ``tests/**`` 之外也没有任何代码依赖本包；本包反过来**只读**
生产库表（``attempt_events``），不写库、不建表、不改迁移。
"""

from __future__ import annotations

__all__ = ["fsrs"]