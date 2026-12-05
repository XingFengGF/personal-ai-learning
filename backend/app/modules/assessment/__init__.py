"""``assessment`` 模块：能力测评（capability）+ 模拟套卷（mock_exam）+ 报告。

P1-5 / P2-4 的最小可用版。边界（DOMAIN_MAP §2.1）：

* 只读 ``QuestionBankService.list_candidates`` 选**已有**题目，不生成题、不建题库；
* 作答证据只经 kernel ``EvidenceEventStore.record`` 写入，绝不直写
  ``attempt_events``（``scripts/check_boundaries.py`` 硬门禁）；
* 能力维度取题目 ``knowledge_point_ids``（必要时用
  ``KnowledgeGraphService`` 把「学段/学科」翻译成知识点），不 import 其他模块内部。

本模块自带三张表（``assessments`` / ``assessment_items`` /
``capability_results``），Alembic revision 由后续统一生成（005），此处不建迁移。
"""

from __future__ import annotations

__all__: list[str] = []