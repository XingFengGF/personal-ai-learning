# 第 8 章（多账号 / 空间隔离 / 学段适配）与第 12 章（技术架构）差距分析

- 日期：2026-12-05
- 对照文本：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md` 第 8 章（行 2044–2614）、第 12 章（行 2698–2891）。
- 对照代码：`backend/app/modules/{identity,questions,knowledge,platform,attempts,planning,ingestion,tutor}/**`、`backend/migrations/**`、`backend/alembic/versions/**`、`backend/app/kernel/{db,config,contracts}/**`、`.github/workflows/ci.yml`、`backend/scripts/check_boundaries.py`。
- 方法：逐条读源码与迁移 DDL，grep 交叉验证调用方；**未改任何代码，未跑测试，未连真实 PostgreSQL / Redis**。行号为本轮快照（2026-12-05，文件未改动）。
- 判定口径：✅ 需求要点在代码中已成立；🟡 部分成立 / 实现了同义但不同名或不同层；❌ 缺失（含"字段在、逻辑不在"）。
- 工作量口径：S=0.5、M=1–2、L=3、XL=5 人日（含改表/迁移/服务/测试，不含前端排期与真机部署）。

## 0. 结论摘要

| 项 | 数值 |
|---|---|
| 核对条目 | **66 条**（第 8 章 41 条 + 第 12 章 25 条） |
| 已实现 ✅ | **22 条** |
| 部分 🟡 | **35 条** |
| 缺失 ❌ | **9 条** |
| V1 缺口（需写代码/迁移才能消除） | **41 条**（❌7 + 🟡34），合计 **≈ 84 人日**（P50） |
| 非 V1 预留（V2/V3/前端） | 3 条，≈ 18 人日（含 `projects` 两张表折算 3 人日） |
| 全部缺口合计 | 44 条，≈ 102 人日 |

一句话：**"账号级画像 + 学段公共题库"这一层（8.1/8.2/8.3 的数据模型主干、8.4 两层图谱、8.5 JSONB 配置、8.6 认证）已经落地且质量不低；真正缺的是"制度层"——CI 过滤键门禁、专用发布角色、审核闭环（近重复/撤销发布）、mixed 的 `active_stage_tag`、8.8 的跨学段映射与继承，以及 12.1 的对象存储与向量读路径。**

---

## 1. 汇总表

### 1.1 按章节

| 范围 | 条数 | ✅ | 🟡 | ❌ | V1 缺口条数 | V1 人日 | 非 V1 人日 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 8.1 三种归属与典型场景 | 4 | 1 | 2 | 1 | 3 | 5.0 | 0 |
| 8.2 隔离（触发器 / 复合外键 / CI 门禁） | 8 | 3 | 4 | 1 | 5 | 10.0 | 0 |
| 8.3 三层题库 / 错题 / 贡献审核 / 权限 | 10 | 3 | 7 | 0 | 7 | 14.0 | 0 |
| 8.4 两层图谱与 taxonomy | 5 | 2 | 2 | 1 | 3 | 6.0 | 0 |
| 8.5 学段 JSONB 与三段新配置 | 3 | 2 | 1 | 0 | 1 | 1.0 | 0 |
| 8.6 认证 / 邀请 / 切换 | 4 | 2 | 2 | 0 | 2 | 3.0 | 0 |
| 8.7 待确认队列两类入口 | 2 | 0 | 2 | 0 | 2 | 5.0 | 0 |
| 8.8 账号级画像与跨学段继承 | 5 | 2 | 2 | 1 | 3 | 7.0 | 0 |
| **第 8 章小计** | **41** | **15** | **22** | **4** | **26** | **51.0** | **0** |
| 12.1 技术路线差异 | 9 | 2 | 6 | 1 | 6 | 18.0 | 5.0 |
| 12.2 可插拔三类机制 | 4 | 1 | 2 | 1 | 2 | 3.0 | 5.0 |
| 12.3 逻辑数据域 17 域与防呆字段 | 5 | 3 | 2 | 0 | 2 | 3.0 | 3.0 |
| 12.4 数据治理 | 7 | 1 | 3 | 3 | 5 | 9.0 | 5.0 |
| **第 12 章小计** | **25** | **7** | **13** | **5** | **15** | **33.0** | **18.0** |
| **合计** | **66** | **22** | **35** | **9** | **41** | **84.0** | **18.0** |

> 12.1 的 V1 人日含前端 PWA 离线缓存 5 人日（"前端 PWA"行，归属前端 agent，列出但不应计入后端排期）。

### 1.2 按缺口性质归堆（便于排期）

| 性质 | 条目（按 §2 明细表的需求名定位） | 人日 |
|---|---|---:|
| ① 制度/门禁缺失 | 8.2 纵深约束、8.2 CI 门禁、8.3 审核权限与 DB 写边界 | 8.0 |
| ② 数据模型分叉与字段缺失（迁移项） | 8.1 核心表关系、8.2 attempt_events 上下文、8.3 统一题目表、8.3 个人题集、8.3 贡献表、8.3 审核事件、8.7 队列表、12.2 三类演进机制、12.2 数据演进、12.3 17 个数据域、12.3 全表三件套 | 18.0 |
| ③ 业务流程未闭环（审核、待确认、邀请、重置） | 8.3 贡献审核流程、8.6 邀请、8.6 明确不做、8.7 两个入口、8.4 裁剪表 | 11.0 |
| ④ 8.1/8.8 归属语义（mixed 学段、跨学段映射与继承） | 8.1 典型场景、8.1 mixed 规则、8.8 跨学段概念映射、8.8 选择性继承、8.8 原始证据不迁移 | 11.0 |
| ⑤ 检索与数据质量 | 8.3 检索规则、8.5 五内核适配（question_types）、8.4 taxonomy 四约束、8.4 错误类型分类法 | 6.0 |
| ⑥ 12.1 基础设施 | 主库 PG、pgvector、pg_trgm、对象存储、AI 接入 | 13.0 |
| ⑦ 12.4 合规 | 外发必脱敏、不整批外发明细、成本同账、分级留存与导出、未成年人 | 9.0 |
| ⑧ 前端 / V2 预留 | 前端 PWA、Redis（ARQ）、灰度影子、先验偏见、`projects` 两张表 | 23.0 |
| ⑨ 边界与退出策略 | 8.2 归属键声明、8.2 成员退出与降级 | 3.0 |
| **合计** | — | **102.0** |

---

## 2. 明细表

> 路径均相对仓库根目录；`文件:行号` 为证据位置。

### 2.1 8.1 三种归属边界（行 2044–2118）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 三种归属 2048–2058 | 账号级 / space 级 / 学段公共资源三类分开，不再都挂 `space_id` | `questions.scope`+`stage_tag`：`backend/app/modules/questions/models.py:94-101`；`user_knowledge_states` 无 `space_id`：`backend/app/modules/attempts/models.py:157-175`；space 级 mixin：`backend/app/kernel/db/base.py:53-60` | ✅ | 结构层已分三类，注释与 `docs/DOMAIN_MAP.md` 一致 | — | — |
| 核心表关系 2063–2102 | `users.is_platform_admin`+唯一索引；`spaces(space_name, stage_tag CHECK 6 值, invite_code, settings)`；`space_memberships.role∈(owner,member)`、`status∈(active,suspended,left)` | `backend/app/modules/identity/models.py:49-147`（`name`:97、`stage_tag`:98 无 CHECK、`kind`:99-101、**无 `invite_code`**）；唯一管理员用 `platform_role='admin'` 部分唯一索引：同文件 55-61；membership `role∈(owner,teacher,student)`：42 行、136 行；`status∈(active,left,removed)`：43 行、139 行 | 🟡 | ①字段名 `name` vs `space_name`；②无 `invite_code`（改用 `space_invitations`）；③role/status 枚举与书不同（书无 teacher/student 拆分，有 suspended 无 removed）；④`stage_tag` 无 CHECK，任意蛇形 tag 可通过（`identity/utils.py:60-68` 只校验格式） | `identity/models.py` + 新 alembic 迁移（补 CHECK 与 `invite_code` 或改文档） | 1.0 |
| 典型场景 2104–2112 | 5 个场景均可成立 | 多 space 不复制画像 ✅（PK=`user_id,knowledge_point_id`）；老师多学生 ✅（membership）；贡献发布副本 ✅（`questions/service.py:1336-1369`）；**"同一用户同时学高中数学与大学编程"缺课程上下文**（全仓无 `course` 概念，`active_stage_tag` 仅 1 处 `getattr`：`backend/app/modules/planning/selector.py:72`） | 🟡 | 跨学段并行只能靠"切 space"实现，无课程级学段 | 引入 `learning_spaces.active_stage_tag` 或 course 表 | 1.0 |
| `mixed` space 规则 2114–2118 | mixed 只表示可容纳多学段；每课程必须 `active_stage_tag`；无学段不得检索/发布 | 学段只有 space 级：`identity/service.py:399-418`；mixed 走 `stage_profiles` 回落并记 log：同文件 757-773；题目检索按 `space.stage_tag`：`questions/service.py:225-256` | ❌ | 无 `active_stage_tag` 字段、无"无明确学段则拒绝"的路径；mixed 实际等价于"回落到默认学段"，与"不得检索/发布"相反 | `questions/service.py::current_stage` + `identity`（新增上下文键）+ 迁移 | 3.0 |

### 2.2 8.2 数据隔离与成员权限（行 2120–2217）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 5 类主归属键与访问规则 2122–2130 | 每张表声明归属类型，按类型选择约束 | 有 `SpaceScopedMixin`（`kernel/db/base.py:53-60`）与模块 docstring 声明；**无机器可读的 `data_scope` 标注** | 🟡 | 声明靠注释，无法被 CI 读取/校验 | 表级 `__data_scope__` 常量 + 门禁读取 | 2.0 |
| `attempt_events` 保留上下文 2134–2136 | `space_id`、`user_id`、题目版本、学段、课程上下文 | `backend/app/modules/attempts/models.py:109-154`（`space_id`:112、`user_id`:115、`question_version`:117、`stage_tag`:118）；**无 `course_id`** | 🟡 | 课程上下文缺席，8.8 第 5 条"保留 course_id"也无法满足 | alembic 迁移 + 写入口 `attempts/service.py` | 2.0 |
| `user_knowledge_states` 账号级 2137–2140 | 无 `space_id`，PK `(user_id, knowledge_point_id)` | `attempts/models.py:165-175` | ✅ | — | — | — |
| 退出 space 不级联删 2141–2143 | 画像/作答仍归本人 | `identity/service.py:603-640` 只改 `status`；`migrations/sql/002_foreign_keys.sql:12-23` 用 `ON DELETE RESTRICT` | ✅ | 无级联删除路径 | — | — |
| 老师/owner 不自动获得学生画像 2144–2146 | 仅 space 内授权视图 | `backend/app/modules/attempts/api.py:102-115` `_target_user`：非管理员指定 `user_id` 直接 403 | ✅ | 缺"space 内学生表现视图"接口（产品功能，非越权漏洞） | 后续 space 视图 | — |
| 数据库纵深约束 2148–2198 | `goals` 复合 FK + `validate_attempt_membership` + `validate_question_scope` + `user_knowledge_states.user_id` FK | FK：`migrations/sql/002_foreign_keys.sql:12-63`；成员触发器：`003_trigger_attempt_membership.sql:27-30`；题目可见性触发器：`004_trigger_question_scope.sql:41-44`；`user_knowledge_states` FK 仅在 PG（002:38-49） | 🟡 | ①全部 PG-only 且**从未在真 PG 执行**（`docs/VERIFICATION.md:256-259`）；②`goals` 用 `(space_id,user_id)` 而非书里的 `(space_id,owner_user_id)`（002:5-8 已注明按实现列名）；③004 按实现列名 `scope/status` 判定，且新增了 `personal` 分支 | 真机 PG 验收；`personal` 的 space 边界需补规则 | 2.0 |
| 迁移脚本 CI 门禁 2200–2207 | 迁移标注 `-- data_scope:`；CI 按表归属检查过滤键（4 条规则） | 仅 `backend/alembic/versions/6551151e80a5_initial_schema.py:21` 一处注释；`backend/scripts/check_boundaries.py:434-440` 六个规则中无 data_scope；`.github/workflows/ci.yml:56-63` 无该步骤 | ❌ | **门禁不存在**：8.2 唯一的"制度性"要求完全落空，`docs/VERIFICATION.md:100` 已自认 ❌ | 新增 `backend/scripts/check_data_scope.py` + CI step（解析 `data_scope` 注释 + 扫描 migration 的裸 UPDATE/DELETE） | 3.0 |
| 成员退出与降级 2209–2217 | `left`/`suspended` 立即撤销；个人数据不删；历史 `space_id` 不改写 | `status∈(active,left,removed)`；`ensure_member` 只认 `active`（`identity/service.py:158-182`） | 🟡 | 无 `suspended` 第四态；"退出后共享资料转移"未实现（属 space 所有权策略，待产品确认） | 加 `suspended` 或文档明确用 `removed` 表达暂停 | 1.0 |

### 2.3 8.3 题目数据模型（行 2219–2394）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 统一题目表 2225–2257 | `source_type`/`visibility`/`review_status`/`content_json`/`content_hash`/`UNIQUE(question_id,stage_tag)`/两个索引 | `backend/app/modules/questions/models.py:86-170`：`scope`:94、`status`:124；**无 `visibility`、`review_status`、`content_json`、`content_hash`**（题干/答案拆成 `stem/options/answer`）；`UniqueConstraint(id,stage_tag)`:164；索引 `ix_questions_stage_quality`:165（非 partial）、`ix_questions_scope_space`:166 | 🟡 | 列名与语义三重分叉（详见 §4）；缺 `content_hash`（近重复检测与幂等都需要）；`status` 值集 `draft/pending/published/rejected/archived` ≠ 书的 5 值 | 二选一统一（建议：补 `content_hash` + 文档对齐 `scope/status`） | 3.0 |
| 个人题集表 2259–2267 | PK `(user_id,question_id,set_kind)`；`set_kind∈favorite/wrong_book/note`；`first_added_at/last_updated_at` | `questions/models.py:231-267`：surrogate `id` 主键、`UniqueConstraint(user,question,kind)`:256-261、`kind∈wrong/favorite/note`:43、`created_at/updated_at` | 🟡 | 枚举值 `wrong` vs `wrong_book`；主键形态与时间戳命名不同 | 迁移对齐或文档对齐（择一） | 1.0 |
| 三类题目资源 2270–2276 | 公共 / space / 个人私有三态可见性 | `questions/service.py:811-858`（`_visibility` + `_visible_clause`） | ✅ | 个人私有实现为独立 `scope='personal'`（书里是 `space+private`），语义可达 | 见 8.3 统一题目表行 | — |
| 个人错题集不复制题 2278–2285 | 只存引用，个人记录永不共享 | `questions/models.py:231-253`（显式无 `space_id`，注释 10-11） | ✅ | — | — | — |
| 删除 `shared_to_space` 2287–2290 | 不得用个人题集字段直接公开 | 全仓无 `shared_to_space`；共享只走 contributions | ✅ | — | — | — |
| 贡献表 2297–2314 | `sanitized_content`、`pii_scrubbed`、`quality_grade`、`duplicate_of`、status 5 值、`reviewed_by/at`、`review_note` | `questions/models.py:270-309`：`ai_preprocess` JSON 收纳 PII/质量证据:291、status 3 值:44/287、`published_question_id`:294 | 🟡 | 缺 6 个独立列；`status` 5→3；**无 `duplicate_of`**，近重复结果无处落库 | 迁移 + `service.py` 写入 | 2.0 |
| 审核事件表 2316–2326 | `action∈edit/approve/return/reject/withdraw/unpublish` | `questions/models.py:312-339`：CHECK 只 3 值:335；字段名 `reviewer_user_id/before/after` | 🟡 | 缺 return/withdraw/unpublish 三个动作 | 扩 CHECK + 服务分支 | 1.0 |
| 贡献审核流程 8 步 2328–2346 | OCR/结构化→用户显式贡献→隐私清理+完整性+质量+近重复→PII 硬门槛→唯一管理员编辑→质量等级第 3.2 节→发布新副本→撤销发布不删个人记录 | 提交：`questions/service.py:484-548`；通过：1267-1407（PII 硬门槛 1303-1309、public 副本 1336-1369、审计 1376-1397）；拒绝/编辑：1409-1490；预处理：1183-1224 | 🟡 | ①近重复检测未实现（`duplicate_candidates` 恒 `[]`：1222）；②无 withdraw/unpublish/return；③OCR/结构化未接贡献入口（ingestion 有 pipeline，但贡献侧只做正则） | `questions/service.py` + 复用 `ingestion/pipeline` | 3.0 |
| 审核权限与 DB 写边界 2348–2363 | 仅 `question_publication_role` 可写 public；`SECURITY DEFINER` 函数；撤销普通角色写权限 | 服务层 `is_admin`：`questions/service.py:258-272`；`_assert_can_edit`:860-877；DB 层 guard：`migrations/sql/005_trigger_public_question_guard.sql:15-62`（用 `current_setting('app.allow_public_question_admin')` 作逃生阀） | 🟡 | ①**没有任何角色/GRANT 的 DDL**；②无 SECURITY DEFINER 函数；③guard 只冻结身份列+禁删，不限制"谁能插 public" | 迁移新增角色 + 发布函数 | 3.0 |
| RetrievalService 检索规则 2365–2394 | 必须 `active_stage_tag`；`quality_grade∈allowed`；private 仅 owner；候选不足不得删条件 | `questions/service.py:225-256`（缺学段抛 422）、835-858（三类 scope + status=published） | 🟡 | 检索**不按 `quality_grade` 过滤** → C 级题可进正式测评候选；`personal` 不看 space（与书统一题目表的 private 语义差） | `_visible_clause` 增加 `allowed_quality_grades` 入参 | 1.0 |

### 2.4 8.4 两层知识图谱（行 2396–2453）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 两层图谱 2396–2401 | 公共 `knowledge_nodes/edges` + space 裁剪 | `backend/app/modules/knowledge/models.py:61-204` | ✅ | — | — | — |
| `space_graph_overrides` 2443–2453 | `(space_id,node_id)` 主键 + `is_enabled`/`custom_prereqs`；读写都要有 | 表：`knowledge/models.py:173-204`（`override_type∈add/remove/reorder`+`payload`）；读路径生效：`knowledge/service.py:809-863`；**无写 API**（`knowledge/api.py` 只有节点/边/能力端点） | 🟡 | 裁剪只能靠直接写库；字段语义改成 `override_type+payload`（`custom_prereqs` 放在 `payload._custom_prereqs`） | `knowledge/api.py` 增 3 个端点 + service | 2.0 |
| taxonomy 导入四硬约束 2403–2433 | 质量最高 B、先修边抽检 10%、`source_ref/license_ref/graph_version`、许可证书面归档 | 导入器：`knowledge/importers/taxonomy.py:17-23`、`111-113`、`731-735`；幂等 upsert 已实现 | 🟡 | 抽检工具、质量等级上限、许可证书面记录流程均缺（只落字段） | `importers/` + `docs/integrations/cn_math_taxonomy.md` | 3.0 |
| 错误类型分类法 2435–2438 | 借 `wrong_question_reasons` 枚举 | `error_taxonomy` 是自由 JSONB：`questions/models.py:114-116`，无枚举/校验 | ❌ | 无分类枚举，tutor 只能靠题目自带列表（`tutor/prompts.py:126-140`） | 定义 `ERROR_TAXONOMY` 常量 + 校验 | 1.0 |
| 明确不做 2440–2441 | 不引题库/不引前端/不跳过裁剪表 | 无题库引入；裁剪表读路径强制 | ✅ | — | — | — |

### 2.5 8.5 学段差异下沉 JSONB（行 2455–2526）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| JSONB 学段配置 + 禁 `if stage` 2455–2487 | `spaces.settings` 分叉；内核一份代码 | `backend/app/kernel/config/defaults.json:292-343`（middle/high/college/vocational/adult 五档）；注入：`identity/service.py:751-773`；同步 registry：793-830；禁分支由 `check_boundaries.py:310-380` HardcodedBranchRule 保证 | ✅ | — | — | — |
| 五内核按配置适配 2489–2497 | LLM/Scheduler/Tutor/Selector/DocumentPipeline 各自读配置 | scheduler/tutor/aqse/llm/parse_profile 均有消费点；**`question_types` 只写入、无消费**（grep 仅命中 defaults 与 identity 注释；`QUESTION_TYPES` 硬编码于 `questions/models.py:41`） | 🟡 | 题型白名单未按学段生效，建题/选题都绕开配置 | `questions/service.py` 建题与筛选读配置 | 1.0 |
| 三段新配置 2510–2526 | `parse_routing` / `budget` / `pii_policy`；`parse_providers` / `pricing` / `external_egress` | `defaults.json:63-83`、`84-94`、`95-98`、`109-161`、`162`、`163-288`；消费点：`ingestion/pipeline.py:226`、`tutor/llm_client.py:736`、`platform/egress.py:56-129` | ✅ | — | — | — |

### 2.6 8.6 轻量认证（行 2528–2551）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 注册/登录/JWT 2528–2533 | bcrypt、`is_active=FALSE`、access 15min + refresh 7d、payload `{user_id,space_id,role}`、中间件注入 | `identity/security.py:84-189`（payload 180-188）；`identity/service.py:186-274`；`identity/dependencies.py:60-71` | ✅ | refresh 不带 `space_id`（安全设计，见 `security.py:125-136`），切换时重签 | — | — |
| Space 邀请 2535–2541 | 老师生成 `invite_code` → 学生填入 | `space_invitations`（token 哈希 + **邮箱绑定**）：`identity/models.py:168-205`；`service.py:465-601` | 🟡 | 无 `spaces.invite_code`；邮箱绑定使"学生自己拿码注册"流程不同（`accept_invitation` 校验 `user.email == invitation.email`：`service.py:574-577`） | 二选一：补 `invite_code` 或改文档 | 2.0 |
| 明确不做清单 2543–2546 | 无 SSO/OAuth/LDAP/邮箱验证/自助重置；但**管理员可重置密码** | 前五项确实没有；`identity/api.py:266-300` 只有 list/activate/deactivate，**无重置密码** | 🟡 | 管理员重置密码缺（书把它当作"自助重置"的替代） | `identity/service.py` + api | 1.0 |
| 切换空间 2548–2551 | 每请求只认 token 的 `space_id` | `dependencies.py:60-71`；`service.py:276-288`（先校验 active membership 再签） | ✅ | — | — | — |

### 2.7 8.7 统一待确认队列（行 2553–2583）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 两个轻量入口 2553–2560 | `queue_type∈(import_fix,content_review,knowledge_conflict,plan_change)`，前端两套交互 | 后端队列可用：`platform/confirmations.py:29-158`；但 `kind∈(question_fix,plan_change,other)`：`platform/contracts.py:35`、`confirmations.py:45-51` | 🟡 | 入口类型与书不符（缺 content_review / knowledge_conflict，多 other）；前端弹窗/页面未验证（本轮只核对后端） | 对齐 kind + 前端 | 3.0 |
| 队列表 DDL 2562–2583 | `queue_type`/`reason`/`impact_summary`/`auto_expire_at`/`idempotency_key`/`resolution` JSON + `(space,user,status,auto_expire_at)` 索引 + **pending 部分唯一索引** | `platform/models.py:94-135`：`kind`、`dedupe_key`、`status`、`resolution_note`(String 500) | 🟡 | ①缺 `auto_expire_at`/`impact_summary`/`reason`/`resolution`(JSON)；②唯一约束是全覆盖 `(space,user,kind,dedupe_key)`（99-105）→ 已解决的同一 key 无法再建，且**无 pending 过滤**；③无过期清道夫，8.7"防堆积"只成立一半 | 迁移 + 定时任务 | 2.0 |

### 2.8 8.8 账号级画像与跨学段继承（行 2587–2614）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 账号级唯一画像 2587–2598 | 一份权威画像；节点不因统一而合并 | `user_knowledge_states` PK + 无 `space_id`：`attempts/models.py:157-175` | ✅ | — | — | — |
| 跨学段概念映射 2599–2600 | `canonical_concept_id` 仅映射确认后填；映射前禁止直接复制掌握状态 | 列存在：`attempts/models.py:175`，但恒 NULL（`docs/VERIFICATION.md:308` 自认）；**全仓无映射表、无确认入口** | 🟡 | 只有列，没有映射数据与审核流程 | 新增 `concept_mappings`（含版本/来源/确认人）+ 管理 API | 3.0 |
| 选择性继承 2601 | 按映射读取旧证据作先验，保留来源/映射版本/证据时间/置信度，不覆盖新证据 | 无实现；`prior_source` 枚举有 6 值（`attempts/models.py:54-61`）但无 peer/importer 继承逻辑 | ❌ | 继承服务完全缺失 | `attempts/service.py` 先验计算 | 3.0 |
| 原始证据不迁移 2602–2604 | `attempt_events` 保留 `space_id/stage_tag/course_id/question_id/question_version/来源/时间` | 缺 `course_id`（见 8.2 attempt_events 行）；其余齐 | 🟡 | `course_id` 缺席 | 同该行 | 1.0 |
| 画像权限边界 2606–2613 | 本人完整；owner/teacher 仅 space 视图；退出不删 | `attempts/api.py:102-115` | ✅ | — | — | — |

### 2.9 12.1 总体技术路线（行 2700–2745）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 前端 PWA 2704–2711 | React+TS、PWA、相机拍题、IndexedDB 弱网作答缓存 + 断网重传 | `frontend/src/main.tsx:18-28` 注册 SW；`frontend/public/sw.js`、`manifest.webmanifest` 存在；**无 IndexedDB / 重传队列**（grep 0 命中） | 🟡 | 离线作答与重传缺；拍题入口未验证（前端由另一 agent 维护，见 `docs/VERIFICATION.md:288-289`） | frontend（不计后端排期） | 5.0（前端） |
| 后端 2713–2718 | Python+FastAPI、按域高内聚模块 | `backend/app/modules/` 11 个模块 + `kernel/contracts` 跨模块契约 | ✅ | — | — | — |
| 主库 PostgreSQL 2722 | PostgreSQL | 默认 SQLite（`.env.example:24`）；compose 有 PG（`docker-compose.yml:20-40`）；CI 全 SQLite | 🟡 | 生产路径未实测 | 真机验收 | 2.0 |
| pgvector halfvec+HNSW 2723–2724 | `halfvec` + `m=16/ef_construction=128` 混合检索 | `alembic/versions/003_pgvector_embedding_vec.py:60-150` 建**空列+索引**；V1 读路径仍是 JSONB + Python cosine：`ingestion/retrieval.py:322` | 🟡 | 索引建了但无人用，检索退化为关键词 | `retrieval.py` 切 `embedding_vec` | 5.0 |
| pg_trgm 2725 | 全文检索 | `migrations/sql/006_indexes.sql:20-33` 按扩展建 gin_trgm 索引；查询仍 `ILIKE`：`retrieval.py:244-268` | 🟡 | 索引对 `%kw%` 的 ILIKE 基本用不上 | 查询改 `similarity()`/tsvector | 1.0 |
| Redis V1 必选 2726–2727 | ARQ 队列、熔断状态、kill switch 镜像、配置缓存；单实例 + AOF | `backend/app/adapters/redis_store.py` 全套降级（`InMemoryKV` 回落）；熔断存储与 killswitch 镜像已接；AOF：`docker-compose.yml:47-54`；**无 ARQ**（该包全仓 0 命中） | 🟡 | 无任务队列（书自身在 2741-2745 又写"V1 用 background tasks，量上升后接 ARQ"→ **口径矛盾，待确认**）；Redis 未实机 | 引 ARQ 或文档明确 V1 不用 | 5.0（V2） |
| 对象存储 2728 | 本地对象存储 / S3 兼容抽象，保留原始 PDF/图片/扫描件 | 只有 `source_documents.storage_uri` 字符串列（`ingestion/models.py:66`）；**无存储适配器、无桶、无上传落盘** | ❌ | 原始文件无处可存，只能存文本/URI | 新增 `app/adapters/storage/` + 迁移 | 3.0 |
| AI 接入 2730–2739 | `LLMClient`→自有网关；本地零模型；外调记账/预算/PII/`external_task_id` | `adapters/llm_gateway.py`、`tutor/llm_client.py:736`、`llm_call_logs`（`tutor/models.py:40-71`，含 `pii_scrubbed`/`cost_class`） | 🟡 | 无真实网关实例验证（`docs/VERIFICATION.md:356`） | 接网关验收 | 2.0 |
| 异步任务 2741–2745 | V1 background tasks + DB 任务表（断点恢复/自愈），后续 ARQ | `ingestion/api.py:271,345` 用 `BackgroundTasks`；`parse_tasks`（`ingestion/models.py:89-140`）+ `ingestion/worker.py` | ✅ | worker 未进 compose（`docs/VERIFICATION.md:327`） | 部署清单补 worker | — |

### 2.10 12.2 可插拔与软热更新（行 2747–2767）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 三类演进机制 2747–2755 | ①配置软热更 ✅；②核心算法插件化（ABC+Pydantic，灰度/影子）；③数据结构演进 ✅ | ①`platform/config_service.py:121-146`（publish/rollback + 版本历史）；②`kernel/contracts/*` 五个 ABC + **dataclass**（如 `contracts/estimator.py:22-57`）；③3 个 alembic revision + JSONB + `SchemaVersionMixin`（`kernel/db/base.py:42-50`） | 🟡 | ②用 dataclass 而非书写的 Pydantic Schema；③`attempt_events`、`user_question_set_items` 无 `schema_version` | 补 schema_version / contracts 引 Pydantic | 2.0 |
| 五大引擎 ABC 2757–2767 | `CognitiveStateEstimator`/`ReviewScheduler`/`QuestionSelector`/`DocumentParser`/`ModelProviderGateway` | `kernel/contracts/estimator.py`、`scheduler.py`、`selector.py`、`document.py`、`llm.py` 全部存在并被实现方继承 | ✅ | — | — | — |
| 灰度/影子运行 2754、2767 | 灰度分流或影子对比 | `defaults.json:14` `scheduler_poc.enabled=false`；`:27-30` `intervention_experiment.enabled=false`；`strategy_experiments` 只有空表（`platform/models.py:254-268`） | ❌ | 无灰度/影子通道（`evaluation` 只有离线 `run`，见 `docs/gap/shared-kernels.md:31`） | 复用 `evaluation` 做 shadow | 5.0（V2） |
| 数据演进 2755 | Alembic + JSONB 扩展槽 + `schema_version` | 3 个 revision；`SchemaVersionMixin` | 🟡 | 两张表缺 `schema_version` | 迁移补齐 | 1.0 |

### 2.11 12.3 逻辑数据域与防呆字段（行 2769–2817）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 17 个数据域 2769–2791 | 37 张核心表 | 实际 44 张表，覆盖 34/37（缺 3 张，见 §3） | 🟡 | `user_memory_facts`、`projects`、`project_milestones` 不存在 | 建表 | 2.0（+3.0 V2） |
| `attempt_events` 防呆 2795–2800 | 16 个字段（E1–E6、L0–L4、`soft_evidence_weight`、`external_task_id` 等） | `attempts/models.py:109-154` 全齐（含 `client_attempt_id`、`corrects_attempt_id`、`estimator_version`） | ✅ | — | — | — |
| `user_knowledge_states` 防呆 2802–2810 | 22 字段 + `mastery_prob/uncertainty` 不落库 | `attempts/models.py:171-237` 全齐（派生值确实未落库，注释 158-163） | ✅ | — | — | — |
| `knowledge_chunks` 防呆 2812–2814 | `parse_generation`/`index_version`/`chunk_type`(含 `latex_heavy`)/`source_page`/`source_bbox`/`owner_acl` | `ingestion/models.py:173-182` 全齐 | ✅ | — | — | — |
| 全表三件套 2816–2817 | `space_id` + `schema_version` + `created_at/updated_at` | 多数表具备；`attempt_events` 无 `schema_version`（`attempts/models.py:68`）；`questions.space_id` 可空（按 8.3 设计合理） | 🟡 | 见 §3 备注 | 迁移 | 1.0 |

### 2.12 12.4 数据治理与隐私（行 2819–2888）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 外发必脱敏 2825–2828 | `pii_scrubbed=FALSE` 一律拒发（代码断言） | `platform/pii.py:50-90`（哈希+占位符，明文只在进程内）；`tutor/pii.py:120-150` `enforce_pii_policy`；`ingestion/pipeline.py:633` | 🟡 | 断言挂在各调用点，**无统一出口封装**；新增外发通道容易漏 | 统一 `EgressGuard` 组合 PII+白名单 | 1.0 |
| 不整批外发明细 2829–2832 | 只能单题单人最小上下文，或 n≥30 聚合 | 无任何代码约束/校验 | ❌ | 无门禁，纯靠自觉 | 出口层校验 payload 规模与明细标志 | 2.0 |
| 成本与数据同账 2833–2834 | 每次外发留 `space_id/user_id/cost_class/pii_scrubbed/external_task_id` | `llm_call_logs`（`tutor/models.py:43-71`）；`parse_tasks.external_task_id`；`agent_tasks.cost_credits` | 🟡 | 无"这个学生的数据发给过谁"的查询视图 | 只读接口 | 1.0 |
| 外发白名单 2836–2857 | 4 通道、`deny_by_default=true`、`retention_external_days=0`、`audit_every_call` | `platform/egress.py:69-129`（fail-closed）+ `defaults.json:109-161` | ✅ | `retention_external_days` 只被回显，未被强制（`egress.py:194-206` 自注） | — | — |
| 数据分级与留存 2859–2871 | L3 在线 24 个月后归档、删空间级联、L0 KEK 加密、一键导出 | 明文不落库（`pii.py:1-6`）；**无留存/归档任务、无导出 API、无 KEK** | 🟡 | 3 项缺失 | 定时任务 + `GET /me/export` | 3.0 |
| 未成年人 2873–2880 | `guardian_consent_at` 门控拍照导入与 AI 讲解；`peer_aggregate` 排除；报告简单模式 | 字段存在（`identity/models.py:145`）但**全仓无读取方**（grep 仅 2 处：模型与迁移）；无 `peer_aggregate` | ❌ | 字段是死列，无任何门控 | `identity` 门控 + `tutor`/`ingestion` 检查 | 2.0 |
| 先验偏见约束 2882–2888 | 只到知识点粒度、n≥30、季度偏差检查 | 无 `peer_aggregate` 实现（仅枚举值：`attempts/models.py:58`） | ❌ | 无聚合，也无检查 | V2 与 4.5 一起做 | 5.0（V2） |

---

## 3. 12.3 表清单逐表核对（37 张书列核心表 + 10 张实现新增）

图例：**有** = 表存在且关键列可用；**字段差异** = 存在但列名/枚举/约束与书不同；**无** = 表不存在。

| # | 数据域 | 书列核心表 | 实现表 | 有/无 | 字段差异（重要项） |
|---|---|---|---|---|---|
| 1 | 用户与空间 | `users` | `users` | 有 | `is_platform_admin`(bool) → `platform_role`(str)+部分唯一索引（`identity/models.py:55-61,75`）；`is_active` 默认 FALSE 已实现 |
| 1 | | `spaces` | `spaces` | 字段差异 | `space_name`→`name`；**`invite_code` 无**；`stage_tag` **无 CHECK**；多了 `kind∈(individual,class,mixed)`、`status` |
| 1 | | `space_memberships` | `space_memberships` | 字段差异 | `role∈(owner,teacher,student)`（书 owner/member）；`status∈(active,left,removed)`（书 active/suspended/left）；`guardian_consent_at` 有但无人读 |
| 2 | 学习空间 | `learning_spaces` | `learning_spaces` | 字段差异 | 书只给表名；实现为最小列（`space_id/name/subject/settings`），**无 `active_stage_tag`**（`identity/models.py:150-165`） |
| 3 | 目标与计划 | `goals` | `goals` | 有 | `owner_user_id`→`user_id`（`planning/models.py:48`） |
| 3 | | `plans` | `plans` | 有 | `user_id`、`space_id` 齐 |
| 3 | | `tasks` | `tasks` | 有 | 齐 |
| 3 | | `capacity_ledger` | `capacity_ledger` | 有 | `(user_id,day)` 唯一，账号级（`planning/models.py:139-161`） |
| 4 | 题库与特征 | `questions` | `questions` | 字段差异 | **`source_type`→`scope`**（三值，多 personal）；**无 `visibility`**；**`review_status`→`status`**（值集不同）；**无 `content_json`**（拆 stem/options/answer）；**无 `content_hash`**；`UNIQUE(question_id,stage_tag)` 等价存在；partial 索引未做 |
| 4 | | `user_question_set_items` | 同名 | 字段差异 | surrogate PK；`set_kind`→`kind`；`wrong_book`→`wrong`；`first_added_at/last_updated_at`→`created_at/updated_at`；**无 `schema_version`** |
| 4 | | `question_contributions` | 同名 | 字段差异 | 无 `sanitized_content`/`pii_scrubbed`/`quality_grade`/`duplicate_of`/`reviewed_by`/`reviewed_at`/`review_note`；status 5→3；PII/质量收进 `ai_preprocess` JSON |
| 4 | | `question_review_events` | 同名 | 字段差异 | `admin_user_id`→`reviewer_user_id`；`before_json/after_json`→`before/after`；action 6→3 |
| 4 | | `question_profiles_uqfp` | 同名 | 有 | 简化版：单 `profile` JSONB + `schema_version` |
| 4 | | `question_versions` | 同名 | 有 | `(question_id,version)` 唯一快照 |
| 5 | 知识图谱 | `knowledge_nodes` | 同名 | 有 | 主键名 `id`（`node_id` 是 property 别名，`knowledge/models.py:116-120`）；`source_ref/license_ref/graph_version` 齐；`metadata`→列名保留 |
| 5 | | `knowledge_edges` | 同名 | 有 | `relation_type∈(prerequisite,unknown)`，书里的 related/derived/conflicting 刻意不落（`knowledge/models.py:37-39`） |
| 5 | | `space_graph_overrides` | 同名 | 字段差异 | 书 `(space_id,node_id)` PK + `is_enabled` + `custom_prereqs`；实现 surrogate `id` + `(space_id,node_id,override_type)` 唯一 + `payload` JSON（`knowledge/models.py:173-204`） |
| 6 | 能力图谱 | `capability_dimensions` | 同名 | 有 | 五层 `layer` CHECK 齐 |
| 6 | | `question_capability_links` | 同名 | 有 | 只存 `question_id`（不跨模块 FK），符合模块边界 |
| 7 | 作答与学习事件 | `attempt_events` | 同名 | 有 | 12.3 的 16 个防呆字段全齐；**无 `course_id`**（8.8 要求）；**无 `schema_version`** |
| 8 | 个人认知状态 | `user_knowledge_states` | 同名 | 有 | 22 字段全齐；`mastery_prob/uncertainty` 不落库 ✅ |
| 8 | | `user_capability_states` | 同名 | 有 | V1 只建表（注释明确） |
| 9 | 个人知识库 | `source_documents` | 同名 | 有 | `storage_uri` 只是字符串，无存储后端（见 12.1 对象存储行） |
| 9 | | `knowledge_chunks` | 同名 | 有 | 6 个防呆字段齐；`embedding` 是 JSONB（V1），`embedding_vec` 由 003 建空列 |
| 10 | AI 记忆 | `user_memory_facts` | — | **无** | **表不存在**；16.3"记忆断言证据挂载率"因此无被测对象（`docs/VERIFICATION.md:107,265-267`） |
| 11 | Agent 任务/审计/成本 | `agent_tasks` | 同名 | 有 | 含 redacted 输入输出、审批、回滚原因、`cost_credits` |
| 11 | | `llm_call_logs` | 同名 | 有 | 含 `cost_class`、`pii_scrubbed`、`circuit_state`、`fallback_from` |
| 11 | | `parse_tasks` | 同名 | 有 | 幂等键 + `next_poll_at` 状态机 |
| 11 | | `space_cost_monthly` | 同名 | 有 | `(space,month,cost_class)` 主键 + `unpriced_calls` |
| 12 | 成长分析快照 | `growth_snapshots` | 同名 | 有 | `(user,period_type,period_start)` 唯一；V1 建表待填 |
| 13 | 学习策略实验 | `strategy_experiments` | 同名 | 有 | V3 占位表 |
| 14 | 项目与实践 | `projects` | — | **无** | 书标 V2；V1 未建 |
| 14 | | `project_milestones` | — | **无** | 同上 |
| 15 | 待确认队列 | `pending_confirmations` | 同名 | 字段差异 | `queue_type`→`kind`；`idempotency_key`→`dedupe_key`；**无 `auto_expire_at`/`impact_summary`/`reason`/`resolution`**；唯一约束非 partial |
| 16 | LLM 配置 | `space_llm_config` | 同名 | 有 | 每 space 一条 `model_alias` 预设 |
| 17 | 配置中心 | `config_registry` | 同名 | 有 | `(scope,space_id,section)` 唯一 + `version` + `is_active` |
| 17 | | `config_versions` | 同名 | 有 | before/after 快照 + 单调版本，支持回滚 |

**实现新增、书里未列的表（10 张）**：`audit_logs`、`pii_mappings`、`pii_scrub_logs`、`tool_policies`、`space_invitations`、`refresh_tokens`、`tutor_sessions`、`tutor_turns`、`tutor_progress_events`、`example_notes`。

**统计**：书列 37 张 → 存在 34 张（**缺 3 张**：`user_memory_facts`、`projects`、`project_milestones`）；实现共 44 张业务表（`alembic` 自动建 `alembic_version` 后为 45，与 `docs/VERIFICATION.md:367` 的"45 张表"一致）。

### 3.1 特别说明：8.3 的 `scope/status` vs `source_type/visibility/review_status`

这是**全仓最重要的一处文档-代码分叉**（`docs/VERIFICATION.md:260-264` 已标为风险，但未定论）。对照如下：

| 书（2225–2250） | 实现（`questions/models.py`） | 语义是否等价 |
|---|---|---|
| `source_type='public'` + `space_id IS NULL` | `scope='public'` + `space_id IS NULL` | 等价 |
| `source_type='space'` + `visibility='space'` | `scope='space'`（`space_id NOT NULL`） | 等价 |
| `source_type='space'` + `visibility='private'` + `owner_user_id` | `scope='personal'` + `owner_user_id NOT NULL` | **不等价**：实现允许 `personal` 同时带 `space_id`（`models.py:156-163` 注释与 CHECK 均放行），书里 private 必须属于某个 space |
| `review_status∈(draft,pending,approved,rejected,withdrawn)` | `status∈(draft,pending,published,rejected,archived)` | 部分等价：`approved`→`published`；**`withdrawn` 无对应**（`archived` 更接近"下架"）；`status` 还承担了"题目生命周期"语义 |
| CHECK：public 必须 `review_status='approved'` 且 `visibility='space'` | CHECK 只保证 `scope='public' ⇒ space_id IS NULL`（158-163）；`status='published'` 只在服务层置位（`service.py:986`） | **不等价**：数据库层不保证 public 处于发布态 |
| `content_json` 单列 + `content_hash` | `stem/options/answer/solution_steps/error_taxonomy/knowledge_point_ids` 多列；无哈希 | 能力不等价：无 `content_hash` 就没有"规范化内容哈希精确匹配"（8.3 第 4 步） |
| `UNIQUE(question_id, stage_tag)`；`idx_public_questions_stage` 为 partial（`WHERE source_type='public' AND review_status='approved'`） | `UniqueConstraint('id','stage_tag')`；`ix_questions_stage_quality` **非 partial** | 唯一性等价；索引选择性更差（含草稿/归档） |

**影响链**：`validate_question_scope()` 已按实现列名适配（`migrations/sql/004_trigger_question_scope.sql:4-11` 有说明），所以**功能能跑**；但 8.3 的"数据库层保证 public 必定是 approved"、"个人题必须挂 space"、"内容哈希去重"这三条语义在 DB 层不成立。建议 lead 一次性裁决：**改文档对齐实现**（成本 S，风险：未来共享/上架流程要重定义 personal 的 space 归属）或**补列 + 迁移**（成本 M，需回填 `content_hash` 并处理既有 personal 题）。不要继续两边漂。

---

## 4. 迁移与隔离门禁现状（单列）

### 4.1 触发器与复合外键：PG-only，CI 永不执行

| 对象 | 文件:行号 | 触发/生效条件 | 在 SQLite 下 |
|---|---|---|---|
| `002–006` 全部 SQL | `backend/alembic/versions/002_postgres_hardening.py:50-57`（文件清单）、`:63-71`（方言判断） | `op.get_bind().dialect.name == 'postgresql'` 才执行 | **整段 no-op**（只打 debug 日志） |
| `attempt_events` 复合 FK `(space_id,user_id)→space_memberships` | `migrations/sql/002_foreign_keys.sql:12-23` | PG | 不建 |
| `attempt_events.user_id → users`、`user_knowledge_states.user_id → users` | 同上 `:25-49` | PG | 不建 |
| `goals` 成员 FK | 同上 `:51-63`（列名用 `user_id`，非书的 `owner_user_id`） | PG | 不建 |
| `trg_attempt_membership`（active membership 校验） | `003_trigger_attempt_membership.sql:27-30` | `BEFORE INSERT` | 不建 |
| `trg_attempt_question_scope`（题目可见性校验） | `004_trigger_question_scope.sql:41-44` | `BEFORE INSERT OR UPDATE` | 不建 |
| `trg_public_questions_guard` / `trg_public_questions_no_delete` | `005_trigger_public_question_guard.sql:49-62` | `BEFORE UPDATE OF id,scope,space_id,owner_user_id,stage_tag,created_by` / `BEFORE DELETE`，`WHEN OLD.scope='public'` | 不建 |
| pg_trgm / pgvector 索引 | `006_indexes.sql:20-33`；`003_pgvector_embedding_vec.py:60-150` | 扩展存在才建 | 不建 |
| 回滚 | `migrations/sql/down/900_rollback.sql`（24 行，逆序删对象，不删扩展） | PG | no-op |

**关键结论**：

1. **CI 里"迁移冒烟"跑的是 SQLite**（`.github/workflows/ci.yml:111-183`），断言只检查 `users/spaces/space_memberships/attempt_events/questions/knowledge_chunks/config_registry` 七张表存在 + downgrade 清空 + `alembic check` 无漂移。**三个触发器、四条外键（2 条复合 + 2 条单列）在任何 CI 里都没有被执行过一次**，`job3` 恒绿不代表隔离成立。
2. 真正的 PG 验证只做了"离线 `--sql` 语法结构"（`backend/migrations/README.md:25-40`），`docs/VERIFICATION.md:256-259` 已自认"没跑过真实连接"，并点名两处风险：`CREATE TRIGGER ... WHEN` 与 `UPDATE OF` 组合、`current_setting(..., true)` 的 NULL 语义。
3. 应用层兜底是存在的：`SqlEvidenceEventStore.record` 调 `identity.ensure_member` + `questions.get_question_for_attempt`（`attempts/service.py:869-874`、`:952-953`）。所以**SQLite 下不是"没有隔离"，而是"隔离只在应用层"**——绕过服务直连库即可写入非法 `space_id/user_id`，这正是 8.2 要求触发器拦截的场景。
4. `005` 的 guard 有一个 GUC 逃生阀（`SET LOCAL app.allow_public_question_admin='on'`），并且**不限制谁能 INSERT public 行**（只在 UPDATE/DELETE 上拦）。8.3 要求的"发布服务用专用受限角色 + SECURITY DEFINER"因此没有落地（见 8.3 审核权限与 DB 写边界行）。
5. 触发器的覆盖缺口：书里 8.2 只要求 `attempt_events` 两张触发器，实现一致；但 `user_question_set_items`（账号级）与 `space_graph_overrides` 没有任何 DB 层归属校验，且 `space_graph_overrides.space_id` 无 FK（`knowledge/models.py:193`）。

### 4.2 SQL 过滤键扫描：不存在

| 检查项 | 期望（8.2 / 2200–2207） | 现状 | 结论 |
|---|---|---|---|
| 迁移脚本 `-- data_scope:` 标注 | 每张表/每条写语句标注归属 | 仅 `alembic/versions/6551151e80a5_initial_schema.py:21` 一处**注释**（"数据归属（项目书 8.2 的 `-- data_scope:` 门禁标注）"），无逐表标注 | ❌ |
| CI 扫描"裸 UPDATE/DELETE 缺过滤键" | build 失败 | `backend/scripts/check_boundaries.py:434-440` 的 6 个规则是：VendorSdk、LocalAiImport、CrossModuleImport、HardcodedBranch、AgentRawSql、AttemptEventsSql。**没有 data_scope/SQL 过滤键规则**；`ci.yml:56-63` 的 gate 步骤只跑这一个脚本 | ❌ |
| 四条过滤键规则 | space 数据必须带 `space_id`；账号数据必须带 `user_id`；公共题带 `stage_tag`；个人题带 `user_id` | 唯一的近似物是 `AttemptEventsSqlRule`（`check_boundaries.py:406-433`）：只允许 `app/modules/attempts/` 里出现 `attempt_events` 的裸 SQL，与"过滤键"无关 | ❌ |
| 违例可复现 | 有负例用例 | `docs/VERIFICATION.md:100` 明确标 ❌："没有针对 `migrations/**` 的 SQL 过滤键扫描" | ❌ |

**建议的最小实现**（3 人日，见 8.2 迁移 CI 门禁行）：新增 `backend/scripts/check_data_scope.py`，规则与书 2200–2207 对齐：

1. 解析 `migrations/**/*.sql` 与 `alembic/versions/*.py` 里每个 `op.execute` 的 SQL；
2. 对 `UPDATE`/`DELETE` 按表名查归属映射（`account|space|stage_public|global`），要求出现对应过滤列；
3. 对 `SELECT ... FROM questions` 要求出现 `stage_tag` 或 `user_id`（二选一按 scope）；
4. 表归属映射从模型上的 `__data_scope__` 读取（配合 8.2 归属键声明行），缺失即失败；
5. 加负例 fixture + CI step，保证"门禁本身可失败"。

---

## 5. Top 10 缺口（按"会不会咬人"排序）

| # | 缺口 | 证据 | 影响 | 工作量 |
|---|---|---|---|---|
| 1 | **8.2 的 CI 过滤键门禁完全不存在** | `check_boundaries.py:434-440`；`ci.yml:56-63`；`VERIFICATION.md:100` | 8.2 是本章唯一的"制度性"要求；没有它，"隔离正确"只能靠人工 review，后续任何迁移都可能悄悄破坏隔离 | 3.0 |
| 2 | **三个触发器 + 四条外键只在 PG 生效，而 CI 永远跑 SQLite** | `002_postgres_hardening.py:63-71`；`ci.yml:111-183` | 隔离门禁在 CI 恒绿；真 PG 上第一次跑可能出现 `CREATE TRIGGER`/`current_setting` 语义问题 | 2.0 |
| 3 | **`questions` 表与 8.3 DDL 三重分叉（scope/status vs source_type/visibility/review_status，且无 content_hash）** | `questions/models.py:86-170` | 后续所有题目/审核/共享功能的语义基线不清；近重复检测（书第 4 步）无实现基础 | 3.0 |
| 4 | **贡献审核缺近重复检测与撤销发布** | `questions/service.py:1183-1224`（`duplicate_candidates: []`）、`:1409-1490`（无 withdraw/unpublish） | 公共题库质量门与"可撤回"不成立；发布错了只能改库 | 3.0 |
| 5 | **无专用发布角色 + guard 用 GUC 逃生阀** | `005_trigger_public_question_guard.sql:15-62`；无 GRANT/角色 DDL | 8.3"普通业务服务不得直接写 public"只靠服务层自觉 | 3.0 |
| 6 | **`mixed` 场景没有 `active_stage_tag`** | `identity/service.py:757-773`（回落默认学段）；全仓无 `active_stage_tag` 字段 | 8.1 第三类归属在 mixed space 下不成立；"无学段不得检索/发布"反向实现 | 3.0 |
| 7 | **8.8 跨学段映射与继承只有列没有逻辑** | `attempts/models.py:175`（恒 NULL）；无映射表、无继承服务 | 8.8 是 v2.4 的核心新增，现在是"数据库有个字段" | 6.0（映射 3 + 继承 3） |
| 8 | **8.7 队列 kind/字段与书不符、无过期清道夫** | `platform/contracts.py:35`；`platform/models.py:99-135` | 两个入口无法按书实施；已解决项占用 dedupe 键，无法重新推送 | 5.0（入口 3 + 表 2） |
| 9 | **12.1 存储与检索只落一半：无对象存储、pgvector 索引不消费** | `ingestion/models.py:66`（只有 URI）；`003_pgvector_embedding_vec.py` vs `retrieval.py:322` | 原始 PDF/图片无处存；"混合检索"实际退化为关键词 | 8.0（对象存储 3 + pgvector 5） |
| 10 | **12.4 未成年人保护字段是死列** | `identity/models.py:145`（grep 无读取方）；无 `peer_aggregate` | 合规红线：初中/高中账号注册即可用拍照导入与 AI 讲解 | 2.0 |

---

## 6. 待确认（不确定，不下结论）

1. **`spaces.stage_tag` 是否要 CHECK 六个值**（含 `mixed`）？现在 `validate_stage_tag` 只校验蛇形格式（`identity/utils.py:60-68`），任意 `stage_tag` 都能建 space；书 2081 写了 CHECK，实现没有。
2. **8.1 的 `active_stage_tag` 挂在哪一层**？（`learning_spaces`？新建 course？`spaces.settings`？）—— 决定 mixed 规则的落点与迁移量。
3. **12.1 异步任务口径矛盾**：2726 说"Redis（V1 必选）：ARQ 任务队列"，2743 又说"V1 用 background tasks + 数据库任务表，量上升后接 ARQ"。取哪个为准决定 ARQ 是否算 V1 缺口。
4. **`user_memory_facts` 是否属 V1**：12.3 未标 V2（`projects` 明确标 V2），但 16.3 有验收指标。本轮按 V1 计（2 人日）。
5. **8.3 个人题是否允许跨 space**：实现的 `scope='personal'` 可以带 `space_id` 且可见性只看 owner（`models.py:156-163`、`service.py:829-832`），书里 private 必须属于 space。需产品裁决。
6. **成员状态是否需要第四态 `suspended`**：书 2093 有 `suspended`，实现用 `left/removed`。
7. **8.6 邀请是否保留邮箱绑定**：实现强制 `user.email == invitation.email`（`service.py:574-577`），与"老师生成码、学生自己填"的极简流程不同；若保留，需在文档写明前置条件（学生须用被邀邮箱注册）。
8. **8.7 两个"轻量入口"的前端归属**：本轮只核到后端表/服务，前端弹窗与页面是否存在未验证。
9. **`trg_public_questions_guard` 的 GUC 逃生阀**是否可接受（安全评审口径）——它是"手工修数据"的口子，也是绕过 DB 写边界最直接的路径。
10. **pgvector 读路径是否 V1**：12.1 写 pgvector 做混合检索，但实现 V1 明示走 JSONB + Python cosine（`ingestion/retrieval.py:322`、`006_indexes.sql:2-4`）。按 V1 计 5 人日，可延期。

---

## 7. 证据文件索引

| 文件 | 用途 |
|---|---|
| [`backend/app/modules/identity/models.py`](../../backend/app/modules/identity/models.py) | users/spaces/memberships/invitations/refresh 表 |
| [`backend/app/modules/identity/service.py`](../../backend/app/modules/identity/service.py) | 注册/登录/切换/邀请/学段默认值注入 |
| [`backend/app/modules/questions/models.py`](../../backend/app/modules/questions/models.py) | 题目/版本/个人题集/贡献/审核事件 |
| [`backend/app/modules/questions/service.py`](../../backend/app/modules/questions/service.py) | 可见性、贡献审核、发布副本 |
| [`backend/app/modules/knowledge/models.py`](../../backend/app/modules/knowledge/models.py) | 两层图谱/能力图谱 |
| [`backend/app/modules/knowledge/service.py`](../../backend/app/modules/knowledge/service.py) | 裁剪读路径 `_visibility_clause`（809-863） |
| [`backend/app/modules/platform/models.py`](../../backend/app/modules/platform/models.py) | 配置/待确认/审计/成本/策略实验 |
| [`backend/app/modules/platform/confirmations.py`](../../backend/app/modules/platform/confirmations.py) | 待确认队列服务 |
| [`backend/app/modules/platform/egress.py`](../../backend/app/modules/platform/egress.py) | 外发白名单闸门 |
| [`backend/app/modules/attempts/models.py`](../../backend/app/modules/attempts/models.py) | attempt_events / user_knowledge_states |
| [`backend/app/modules/ingestion/models.py`](../../backend/app/modules/ingestion/models.py) | source_documents / knowledge_chunks / parse_tasks |
| [`backend/app/kernel/db/base.py`](../../backend/app/kernel/db/base.py) | SchemaVersion / SpaceScoped mixin |
| [`backend/app/kernel/config/defaults.json`](../../backend/app/kernel/config/defaults.json) | 学段 profiles 与三段新配置 |
| [`backend/migrations/sql/`](../../backend/migrations/sql/) | 002–006 PG-only DDL、`down/900_rollback.sql` |
| [`backend/alembic/versions/002_postgres_hardening.py`](../../backend/alembic/versions/002_postgres_hardening.py) | 方言判断（PG-only no-op） |
| [`backend/scripts/check_boundaries.py`](../../backend/scripts/check_boundaries.py) | 现有 6 条架构门禁（无 data_scope） |
| [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) | 4 个 job，迁移冒烟用 SQLite |
| [`docs/VERIFICATION.md`](../../docs/VERIFICATION.md) | 既有自认缺口（§7 第 1–4、7 条） |

> 本文件只做核对与建议，未修改任何代码或迁移；所有"建议落点"均为方向性建议，实施前需按 [`docs/MODULE_GUIDE.md`](../MODULE_GUIDE.md) 的模块边界与契约流程排期。
>
> 本文件路径：`docs/gap/tenancy-architecture.md`。Top 10 见 §5，待确认项见 §6。