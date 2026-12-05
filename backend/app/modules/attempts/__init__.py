"""``attempts`` 模块：作答证据（``attempt_events``）与认知状态（账号级）。

对外只暴露 :mod:`app.modules.attempts.contracts`（``KnowledgeStateService`` /
``KnowledgeStateView``）；``EvidenceEventStore`` / ``CognitiveStateEstimator``
走 kernel 契约注册。其他模块**不得**直接写 ``attempt_events``。
"""