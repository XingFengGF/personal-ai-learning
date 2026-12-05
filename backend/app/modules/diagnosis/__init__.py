"""``diagnosis`` 模块：项目书 4.4 冷启动第 0 层与第 1 层。

- **第 0 层（注册期先验降级链）**：``user_prior_signals`` 表 +
  :class:`app.modules.diagnosis.contracts.PriorSignalService`。``attempts`` 的
  ``StateRepository`` 通过 ``prior_provider`` 回调注入本服务（依赖倒置），
  因此 ``attempts`` 不需要 import 本模块的实现。
- **第 1 层（节点化诊断）**：``diagnosis_sessions`` / ``diagnosis_nodes`` /
  ``diagnosis_verdicts`` 三张表 + :class:`~app.modules.diagnosis.contracts.
  DiagnosisService`，按 ``q_j = clamp(p_k - γ(d_j - 0.5))`` 选题、四条停诊
  规则收敛，结论一律 ``provisional``。

跨模块只允许 import ``app.modules.diagnosis.contracts``。
"""