# `tutor` — AI 导师与 LLM 客户端

项目书 2.1-B / 7.1 / 14.x；DOMAIN_MAP §6；CONTRACTS §1、§13。

本模块是全系统**唯一**允许出现供应商协议细节的业务模块：协议细节被压在
`app/adapters/llm_gateway.py`，业务侧只依赖内核契约
`app.kernel.contracts.llm.LLMClient`。

## 注册的服务

| 契约 | 实现 | 位置 |
|---|---|---|
| `app.kernel.contracts.llm.LLMClient` | `SqlLLMClient` | `llm_client.py` |
| `app.modules.tutor.contracts.TutorService` | `DefaultTutorService` | `service.py` |

其他模块只能 import `app.modules.tutor.contracts`。

## 目录

| 文件 | 职责 |
|---|---|
| `llm_client.py` | PII → 缓存 → 预算 → 熔断 → 适配器 → 记账（同事务） |
| `billing.py` | 单价表（元/百万 token，兼容 per-1k）、预算门禁、月度聚合 |
| `circuit.py` | 供应商级熔断状态机 + `CircuitStore`（内存 / Redis 双写） |
| `progress.py` | `ProgressDetector`：三条确定性「无进展」判据，**不调 LLM** |
| `ladder.py` | L0–L4 纯函数升降级（策略 / 上限 / 同意 / 降级） |
| `rubric.py` | 「清晰理解」结构化 rubric；失败即保守未满足 |
| `prompts.py` | 版本化提示词（`PROMPT_VERSION`），**永不把答案放进提示词** |
| `pii.py` | 脱敏前置闸门（优先 platform.PiiScrubber，缺失用内置保守正则） |
| `service.py` / `api.py` / `schemas.py` | 导师会话、回合、解析、成本、健康检查 |
| `models.py` | 6 张表（见下） |

## 数据表

`llm_call_logs`（space+created 索引）、`space_llm_config`（space 唯一）、
`space_cost_monthly`（space+month+cost_class 复合 PK）、`tutor_sessions`、
`tutor_turns`、`tutor_progress_events`。

为满足 12.3 防呆字段与确定性判定，另加了少量必要列，均向后兼容：

- `llm_call_logs.prompt_version / circuit_state / status / error_code`
  （项目书 1277–1300 要求；`circuit_state` 是判断「网关问题还是我们问题」的唯一依据）
- `space_cost_monthly.unpriced_calls`（项目书 1319 要求单列「未计价」）
- `tutor_turns.error_type / step_records / duration_ms / expected_duration_ms /
  turn_index`（判据 1、2、3 重启后仍需可复现；`turn_index` 规避 SQLite 秒级时间戳排序歧义）
- `tutor_turns.degraded`（模型不可用时写入的兜底文案必须能与真实讲解区分，
  否则事后无法回答「这条到底是 AI 讲的还是模板」）
- `tutor_sessions.no_progress_streak / hint_offered / hint_declined / auto_hint /
  attempt_submitted / viewed_solution_before_answer / force_e3 / l4_consumed`

## 关键规则落点

- **L0 是默认起点**，L0 回合不调用 LLM（只发确定性引导语，零成本）。
- **连续 2 次「无进展」= 一次升级**；升级/询问后 streak 归零，下次重新累计。
- **L0→L1** 默认只「询问」；`auto_hint` 打开才自动升。**L1→L2** 需
  `policy=adaptive_L0L3` 且 `max_hint_level>=2`。**L2→L3** 需用户同意。
  **L3 及其后强制 E3**。**L4** 仅显式请求、`max_hint_level>=4`、单次生效。
- **降级**：rubric 双条件满足 → L0；L1/L2/L3 上重新自主推进 → L1。
- **降级时等级不前进（#11）**：模型不可用 / 空回复时，回合只返回兜底文案
  （`degraded=true`），**`current_hint_level` 保持原值**，`progress.escalated` 为
  false，“询问”也不算发出；但“卡住”的进度（`no_progress_streak`）照常保留，
  模型恢复后同一条件会重新升级——降级只是把升级**推迟**，不是吞掉。学生主动
  `accept_hint` 也遵守这条：请求本身仍算同意（清掉 `hint_declined`），但没拿到
  讲解就不改等级。`tutor.hint_accepted` 事件同理只在真正送达时发。
- **`solution_view` 与 `max_hint_level` 分离**：`on_request` / `after_attempt` /
  `after_hint_ladder`；查看解析即 `viewed_solution_before_answer=true`，
  该次作答 E3，并调 `planning.LearningTaskService.create_retest_task(reason="E3")`；
  planning 缺失或失败时降级发 `attempt.e3` 事件。
- **`force_e3` 是「下一次提交作答必须是 E3」的欠条**：查看解析或到 L3/L4 时记上；
  学习者真正提交一次作答后即解除（L3/L4 期间每轮重算，仍然为真），不会粘住整个会话。
- **rubric 只是「L3 后直接讲解还是继续追问」的开关**，不是查看解析的锁。
- **不写 `attempt_events`**：回合响应直接给 `evidence_type` / `e3_required`，
  由 attempts 模块落事件。

## 稳定性约定（并发与降级）

- **`tutor_turns` 的 `(session_id, turn_index)` 唯一**：`turn_index` 由 `max + 1`
  分配，两个并发回合可能算出同一个号。唯一索引让输的一方被数据库拒绝，服务层捕获
  `IntegrityError` 后重新取号（最多 3 次），历史顺序不会被静默写乱。若历史库已有
  重复行，`009` 迁移会直接失败——那是脏数据，必须人工确认后再升级。
- **预算的「检查 → 调用 → 记账」互斥**（同进程内）：`SqlLLMClient` 的 `chat()` 与
  `embed()` 都按 `(space, cost_class)` 串行这三步，避免两个并发调用同时通过检查后
  一起超支；`embed()` 还会在**每个批次之前**重新查一次预算，防止一次多批调用把
  剩余额度整段花掉。两个边界要说清：① 已经通过检查的那一次调用，其费用要等网关
  返回才知道，仍可能把用量顶到略超上限；② 锁只在单进程内有效，多 worker 部署仍需
  共享存储侧的原子预留。
- **`turn_id` 有值**：回合响应返回本次新建回合的 id（`respond` → 助手回合，
  `accept_hint` → 系统回合），前端可据此定位，不再恒为 `null`。
- **空回复即降级**：模型返回空串/纯空白时按 `DEGRADED_REPLY` 兜底，并标记
  `reply_source="degraded"`、`degraded=true`，绝不把模板文案伪装成 `"llm"`。
- **题干进提示词前截断到 2000 字**（`prompts.MAX_QUESTION_STEM_CHARS`）：题库的
  题干是无长度限制的 Text，整段拼进提示词会撑爆上下文（超时 → 被当成"降级"）。
  截断在提示词里**不留痕迹**（否则"已截断"会跟着系统消息被模型复述给学生），
  只在日志里 warning；两个入口（导师对话、rubric 评分）都走 `clip_question_stem`。
  同一类问题还有历史消息：单条学习者消息上限 8000 字、服务层只回放最近 12 条，
  但 12 × 8000 仍可达 9.6 万字，故 `trim_history` 再按 12000 字预算从旧到新丢弃。
  上游要彻底解决，应在题库导入时限制题干长度。
- **会话只能本人读**：`_fetch_row` 强制要求 `user_id` 并带 `user_id` 过滤，只带
  `space_id` 的上下文（开发头、服务令牌）会得到 401 `user_required`，同一空间
  的其他账号得到 404；不存在"只按空间查"的旁路。
- **拒绝提示的作用域 = 整道题**（产品决策，2026-12-07）：`decline_hint` 之后本题的
  自动升降梯完全静音（不再弹"需要提示吗"，也不会自动升级），对应项目书 252
  "同一题内不再重复弹出提示"。但这不是锁：学生自己点"接受提示"（`accept_hint`）
  会清掉该标记并恢复自动升级——系统不再主动问，学生主动要仍然给。这条规则由
  `test_decline_blocks_further_offers_for_the_question` 和
  `test_explicit_accept_lifts_a_previous_decline` 两条测试钉住，不是口头约定。

## 扩展点

1. **换网关 / 换供应商**：只改 `app/adapters/llm_gateway.py` 的路径与解析
   （`GatewayConfig` + `provider_headers` / `model_headers`）。业务侧零改动。
2. **加模型档（经济/均衡/高质量）**：`space_llm_config` 一行 + 管理接口
   `PUT /api/v1/tutor/llm/config`；价格写 `config_registry.pricing`（热更）。
3. **开 Redis 熔断**：设置 `APP_REDIS_URL` 且安装 `redis`，`try_redis_store`
   自动接管；多 worker 共享、重启不清零。未安装时退回进程内并 warning。
4. **语义缓存（V2）**：`CachePolicy.SEMANTIC` 目前固定降级为 EXACT（隐私评审
   未过）；实现时必须在同 space 分片内检索，并保留 `space_id` + `prompt_version`。
5. **对照实验**：`tutor.experiment.assignment`（块→臂，落 `spaces.settings`）
   与 `docs/experiments/tutor_ladder_v1.md` 预注册属阶段 2，V1 仅读
   `tutor.policy`。

## 已知缺口（V1 有意为之）

- 兜底脱敏只覆盖手机号/身份证/邮箱/银行卡；姓名与地址依赖 `platform`
  的映射表（启动时若 platform 未注册会 warning）。
- 提示词版本通过 `config.llm.prompt_version`（默认 `PROMPT_VERSION`）注入；
  内核契约 `LLMClient.chat` 没有 `prompt_version` 形参，故 rubric 的
  `RUBRIC_PROMPT_VERSION` 只体现在提示词常量与日志的父版本上。
- 熔断按「响应回传的 provider」记录；网关不回传 provider 时按别名聚合，
  此时**不能**声称已实现真正的供应商级熔断（项目书 1309–1312 的阶段 0 阻塞项）。
- `llm_call_logs` 单表 + 索引，未做 PostgreSQL 月分区（Alembic 阶段补）。
- 导师回合一旦拿到 LLM 回复，记账失败只记日志不阻塞用户（避免已付费的答案丢失）；
  代价是极端情况下月度成本会少记，需靠网关账单对账。