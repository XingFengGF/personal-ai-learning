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
- **接受提示的讲解会回到下一轮提示词**（#5）：该回合在库里存为 `SYSTEM`
  （"应允送达"而不是"回答学习者"），但回放历史时会**映射成 `assistant`** 消息
  再交给模型——否则模型看不到自己刚讲过的内容，容易重复讲、自相矛盾。降级回合
  （兜底文案）不进历史。真实情况是"一个映射点 + 一个透传点"：`service._compose_reply`
  先做 `SYSTEM → assistant` 映射并排除降级回合，`prompts.trim_history` 再按
  `user/assistant` 白名单 + 字数预算裁剪（它看到的已经是映射后的消息，白名单不会
  再把 `SYSTEM` 丢掉）。钉住这条的测试是
  `test_accepted_hint_reaches_the_next_prompt_as_assistant` 与
  `test_degraded_turns_are_never_replayed`。
- **E3 复测没建成 = 会话上的欠条，不是事件**（N1）：达到 L3 / 查看解析时应调
  `planning.create_retest_task`；planning 缺失或调用失败时，旧实现只发
  `attempt.e3` 事件，全仓没有订阅者，复测永远不会发生。现在失败会把
  `tutor_sessions.retest_pending` 置真（**首次失败**记一条 ERROR，后续重试只记 debug，
  与并发无关），下一次 `respond` / `accept_hint` 自动重试，成功即清零；会话视图暴露
  `retest_pending` 便于观测。三条边界：① **只有"确定补不了"才不置位**——会话根本没有
  题目、或题目确实没有知识点；读题失败（题库服务临时异常）仍算可重试，否则一次抖动
  就会把欠条清掉；② 重试放在"请求通过全部校验之后"，被拒绝的请求不会顺手建任务——
  `respond` 由 `test_rejected_turn_does_not_create_a_retest` 钉住，`accept_hint` 由
  `test_rejected_hint_request_does_not_create_a_retest` 钉住；③ `attempt.e3` 仍发一次，
  供外部集成用，重试不重发。
  三条已知取舍：**题目被永久删除**（或 id 永久写错）时欠条会一直挂着、每轮重试但只记
  debug——这是刻意的（自动过期会丢掉真实义务），`retest_pending` 在会话视图里可见，
  按此字段查即可发现；**会话一旦 `closed`，欠条也无法再补建**——所有会写库的学习入口
  （`respond` / `accept_hint` / `view_solution` / `decline_hint` / `pause` / 自述评分）
  都会先校验 `status == ACTIVE` 并 409，分别由
  `test_rejected_turn_does_not_create_a_retest`、`test_closed_session_cannot_accept_a_hint`、
  `test_closed_session_cannot_view_the_solution`、`test_closed_session_rejects_every_learner_write`
  钉住；同一回合内"补旧欠条 + 新建 L3 义务"可能调用两次
  `create_retest_task`，planning 按 `(user, knowledge_point, due)` 幂等
  （`planning/tasks.py`），没有数据库唯一约束兜底，也没有原子抢占。
- **历史不保证严格交替**（reviewer P4 取舍）：历史回放只保留最近 12 条、排除降级回合，
  过滤后可能出现"以 assistant 开头"或"连续两条 user"，主流模型 API 接受这种序列，
  故不补占位消息（补了反而会造出假内容）。
- **写库前先拿到模型答复**（N4）：`respond` 过去先把学习者回合落库再调模型，模型抛
  非降级异常（如外发白名单拒绝）时会留下孤儿 `user` 回合、`turn_index` 空洞，等级却
  没更新。现在顺序是"判定 → 取题 → 生成回复 → 写 user 回合 → 写 assistant 回合 →
  合并状态"，模型失败时一条都不写。残留窗口：两次 `_add_turn` 仍是两次提交，若第二次
  插入失败（并发撞索引），第一条已提交——此时会留一条 user 回合，但不会再出现
  "学生什么都没看到却算完成一轮"的语义污染。另一条必须遵守的约定：`_add_turn` 撞号时
  会**重新分配**序号，调用方必须用它的返回值（`turn_index = user_turn.turn_index`），
  否则进度事件会挂到别人的回合、assistant 可能排到本轮 user 之前；由
  `test_respond_uses_the_reallocated_turn_index` 钉住。注意"assistant 紧跟 user"只在
  串行下成立：并发时另一个请求可能占掉 `turn_index + 1`，assistant 会被再分配成
  `+2`（顺序仍正确，只是不再相邻）。
- **没有解析就不算"看过解析"**（#9）：无题会话或题目本身没有解析时，`view_solution`
  直接返回 409 `solution_unavailable`，不再置 `viewed_solution_before_answer` /
  `force_e3`——否则系统会为一份根本看不到的解析记下 E3 义务，污染后续判定。
  空解析（`answer=[]` / `{}` / 纯空白）同样按"没有解析"处理，不会 200 返回空文本。
  题库**读失败**是另一回事：返回 503 `question_unavailable`（可重试），不能报成
  "这道题没有解析"。因此 200 响应里的 `available` 现在恒为 `true`，前端不再依赖
  `available=false` 分支。
- **会话关闭后不能再交互**（reviewer P4 / 三轮）：`respond`、`accept_hint`、
  `view_solution`、`decline_hint`、`pause`、`evaluate_self_explanation` 都先校验
  `status == ACTIVE`，否则 409——其中 `accept_hint` 及后三个的守卫是本轮补的（此前
  已关闭会话上仍能写回合、推进等级、清掉欠条）。
- **rubric 的布尔字段严格解析**（N2）：`bool("false")` 为真，旧实现会把"没学会"
  读成"学会了"。现在只接受 `true/false/1/0/yes/no/y/n`（不分大小写）与原生布尔；
  出现无法识别的写法时整份评分按 `degraded=true`、`satisfied=false` 处理——
  宁可继续追问，也不猜"是"。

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

- **自报错因不作为可信证据**（N5，2026-12-08 决定暂不修）：`error_type` /
  `step_records` 由客户端提交（前端是自由文本框），后端无法验证来源，所以
  "同错两次才升级"既可被"每轮换标签"躲开，也可被"重复同一标签"强行触发。V1 保留
  现状的理由：目前没有独立诊断/判题链路，去掉它会让自动提示明显变迟钝。真实证据应以
  `attempts` 的评分结果为准；接入后需把 `progress.detect` 的输入从"客户端标签"改成
  "服务端判定结果"，这条 README 同时要改。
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