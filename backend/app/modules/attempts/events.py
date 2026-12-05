"""``attempts`` 模块消费的事件主题（集中常量，避免魔法字符串散落）。

主题名本身归 kernel 的 :class:`app.kernel.events.Events` 所有；这里只做
模块内的引用别名，方便 ``module.py`` 与测试共用同一份常量，同时不修改
kernel 的常量表。
"""

from __future__ import annotations

from app.kernel.events import Events

# planning 排程完成后广播；attempts 是 user_knowledge_states 的唯一写入口。
REVIEW_SCHEDULED = Events.REVIEW_SCHEDULED

__all__ = ["REVIEW_SCHEDULED"]