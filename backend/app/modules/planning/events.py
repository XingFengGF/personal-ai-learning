"""``planning`` 模块消费的事件主题（集中常量，避免魔法字符串散落）。

主题名归 kernel 的 :class:`app.kernel.events.Events` 所有；这里只做模块内的
引用别名，供 ``module.py`` 订阅与测试断言共用，不改 kernel 常量表。
"""

from __future__ import annotations

from app.kernel.events import Events

# attempts 写入口发布；E3 作答的 payload 带 requires_variant_retest=True。
ATTEMPT_RECORDED = Events.ATTEMPT_RECORDED

# E3 强制复测任务的 reason（与 tutor 侧 create_retest_task 的口径一致）。
E3_RETEST_REASON = "E3"

__all__ = ["ATTEMPT_RECORDED", "E3_RETEST_REASON"]