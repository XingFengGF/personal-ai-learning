# stage-selection — 学段（`stage_tag`）选择与生效链路审计

- 审计类型：**只读**（未改代码、未做 git 操作、未建/改任何 space；唯一写入=本文件）
- 仓库：`E:\个人ai学习与成长系统项目`
- 线上：`post@192.168.4.1` 的 `personal-ai-backend.service`（`127.0.0.1:8000`，SQLite `/opt/personal-ai-learning/data/app.db`）
- 审计时间：2026-12-05
- 方法：静态读码（带行号）+ 本机配置内核模拟（`ConfigRegistry`，临时脚本在系统临时目录）+ 线上只读 API/DB 查询（登录管理员后仅 `GET`，未打印任何口令）

---

## 0. 结论（一句话）

**不能**：注册、首登、空间设置里**都没有**"选学段"的界面，普通用户连"创建空间"的入口都没有（`/admin/spaces` 被 `platform_role=admin` 闸门挡住），学段只能由管理员在后台用**自由文本**填写，或被邀请进别人建好的 space；一旦想改学段，前端**没有任何入口**（连 `PATCH /spaces/{id}` 的客户端函数都不存在）。

> 定性：**链路不通（半通指"后端 API 支持、前端零入口"）**。
> - 后端支持：`SpaceCreateRequest.stage_tag` / `SpacePatchRequest.stage_tag` 完备，任意已激活用户调 `POST /identity/spaces` 就能自建（`identity/api.py:159-178` **没有** admin 依赖）。
> - 前端不支持：唯一建空间页面受 `AdminGate` 限制，且没有改学段的任何控件。
> - 内容侧空转：学段确实写进了库和配置，但线上 college 空间的公共题库为 **0 题**、知识点图谱只有 **middle** 10 个节点（§3），所以"选对了学段"当下也拿不到该学段内容。

---

## 1. 链路上每一步的"通/断"表

| # | 环节 | 期望 | 证据（`文件:行`） | 判定 |
|---|---|---|---|---|
| 1 | 注册时选学段 | 注册表单可带学段 | `identity/schemas.py:152-157`（`RegisterRequest` 只有 email/password/display_name）；`frontend/src/modules/auth/RegisterPage.tsx:17-23`（三个输入框，无学段） | **断**（设计上不选，但也没有后续补选） |
| 2 | 注册后自动建首个 space | 自动创建 + 默认学段 | `identity/service.py:198-218`（只建 `User`，不建 `Space`）；线上实测注册用户 `current_space_id=null` | **断** |
| 3 | 首登引导页（选学段） | onboarding 路由/向导 | 全仓无 onboarding；`frontend/src/kernel/ui/SpaceRequired.tsx:26-64` 只列**已有** space，文案写"或先创建一个学习空间"却**没有按钮/链接** | **断** |
| 4 | 普通用户建 space 的 UI | 任意用户可建 | `frontend/src/modules/admin/routes.tsx:19` + `AdminSpacesPage.tsx:664-669`（`AdminGate` 包裹）+ `AdminGate.tsx:31`（`platformRole !== 'admin'` 直接拦截） | **断**（仅管理员） |
| 5 | 建空间表单暴露 `stage_tag` | 有学段字段 | `AdminSpacesPage.tsx:388-401`（`input`，`maxLength=32`，placeholder「例如 middle / college」）；提交 `:137` `createSpace({name, stage_tag, kind})` | **通**（但是自由文本） |
| 6 | 学段选项来源 | 来自配置接口 | 前端零处引用 `stage_profiles`（全仓 `grep stage_profiles frontend/src` 无命中）；`AdminSpacesPage.tsx:29` 只硬编码了正则，`:393-400` 只提示两个示例 | **断**（硬编码示例，无枚举） |
| 7 | 提交字段名与后端 schema 一致 | `stage_tag` | 前端 `:137` → `schemas.py:183` `stage_tag: str` | **通** |
| 8 | 建 space 时写入列 + 学段默认配置 | `spaces.stage_tag` + `settings`=profile | `identity/service.py:388-396`（`validate_stage_tag` → `_stage_defaults(tag)` 深合并 → `setdefault("stage_tag", tag)`）；`identity/models.py:98` | **通** |
| 9 | 配置进 `ConfigRegistry`（运行时） | 按 space 隔离的 override | `identity/service.py:421` → `:850-878`（`set_override(space_id, section, value)`）；`kernel/config/registry.py:148-172` | **通** |
| 10 | 启动期回填历史 space | 进程重启后仍在 | `identity/module.py:45` → `service.py:749-779`（逐行 `payload.setdefault("stage_tag", stage_tag)`） | **通** |
| 11 | 改学段的后端能力 | `PATCH /spaces/{id}` 支持 | `schemas.py:192`；`api.py:191-210`；`service.py:456-482` | **通**（仅 API） |
| 12 | 改学段的前端入口 | 设置页/空间管理页可改 | `frontend/src/modules/admin/api.ts:104-122` 只有 `listSpaces` / `createSpace`；全仓无 `updateSpace`、无 `PATCH ${IDENTITY}/spaces`；`modules/settings/*` 无 `stage` 任何命中 | **断** |
| 13 | 改学段后配置热更 | 立即生效、按新学段重算 | `service.py:468-481`（`stage_changed` 且未传 `settings` 时 `_stage_defaults(新学段)` → `_sync_space_settings`） | **通**（有陈旧段残留，见 §4-S3） |
| 14 | 换学段后旧数据一致性 | 旧 space 题/测评可迁移或提示 | 无迁移；`questions/service.py:975-980` 要求 `row.stage_tag == 当前学段`，换学段后本空间旧题立即判 `stage_mismatch` 不可见 | **断** |
| 15 | 学段合法性校验（枚举） | 必须是 `stage_profiles` 的键 | `identity/utils.py:60-68` 只校验 `^[a-z][a-z0-9_]{1,31}$`；`service.py:814-830` 未命中 profile 时**静默**回落默认学段（仅 `logger.info`） | **断**（拼错即静默降级） |
| 16 | 占位学段提示 | 告诉用户"暂按 X 处理" | `kernel/config/defaults.json:397-418`（vocational/adult 只有 `_note`，且是内部键，不进 API）；前端/接口无任何提示 | **断** |

---

## 2. 学段生效矩阵（模块 × 是否真按学段取值）

| 消费点 | 取值方式 | 证据（`文件:行`） | 真按学段？ |
|---|---|---|---|
| 题库可见性 / 列表 | **identity 优先**：`space.stage_tag`，回退 `config.get(space_id,"stage_tag")` | `questions/service.py:237-267`、`:425`、`:987-1010` | ✅ 是 |
| 选题（AQSE selector） | **只读配置**：`config.get(space_id,"stage_tag")`（`ctx.active_stage_tag` 分支是死代码） | `planning/selector.py:248-261`；`kernel/contracts/context.py:13-20`（`RequestContext` **无** `active_stage_tag` 字段，全仓仅 selector 一处 `getattr`） | ✅ 间接（配置由建 space 时灌入） |
| 调度间隔 `scheduler.interval_scale` | `config.get(space_id,"scheduler")` | `planning/scheduler.py:288-311`；`planning/api.py:754-763`；消费 `planning/intervals.py:60-74` | ✅ 间接（线上实测 college=1.0） |
| 解析路由 `parse_routing` + `parse_profile` | `config.get(space_id,"parse_routing")` + `stage_profiles[stage].parse_profile` | `ingestion/options.py:143-157`；`ingestion/pipeline.py:466-477`；`ingestion/routing.py:115-141` | ⚠️ **半**：`parse_profile` 的值 `textbook`/`academic_latex` **不是** `parse_routing` 的键；middle/high/vocational/adult 全靠"第一条路由（k12）"兜底，只有 `college` 因学段名与路由键**同名**才真正命中（§2.1 实测） |
| 导师策略（提示等级/解析可见性/模型） | `config.get(space_id,"tutor")` / `"llm"` | `tutor/service.py:117-131`；`tutor/ladder.py:60-86` | ✅ 间接 |
| 导师**提示词文本** | 只按 L0–L4 组装，**没有任何学段上下文** | `tutor/prompts.py:82-119`（`system_prompt(level)` / `build_tutor_messages` 均无 stage 入参）；全 `tutor/*.py` 无 `stage_tag` 读取 | ❌ **未生效**（学段只改"能用到第几级"，不改"说什么"） |
| 每日负荷 / 容量 | `config.get(space_id,"capacity")` | `planning/scheduler.py:316`、`:1169`；`planning/tasks.py:1530`、`:1572` | ⚠️ 间接，且 `high` profile **没有** `capacity`（`defaults.json:379-386`）→ 静默用全局 middle 值（§4-S3/S6） |
| 评估 / 冷启动口径 | **与学段无关**：三档口径是固定常量 | `evaluation/contracts.py:21-23`、`:97`；`evaluation/dataset.py:655-660`；全模块无 `config.get`/无 `stage` | ❌ 不适用（不是"没生效"，是设计上学段不参与） |
| 知识点图谱 | **查询参数** `stage_tag`，默认空=全部学段 | `knowledge/api.py:114`、`:337`、`:357`；前端 `graph/GraphPage.tsx:45-51`（初始值取 URL，**不**取当前 space 学段） | ❌ 默认不按学段（线上 college 空间可浏览 middle 节点） |
| 诊断（冷启动第 0/1 层） | **identity 优先**，配置兜底 | `diagnosis/service.py:549-575` | ✅ 是 |
| 测评（模拟考/能力测） | **identity 优先**，配置兜底 | `assessment/service.py:473-490` | ✅ 是 |
| 个人题 / 错题本 | `personal` 分支**不看学段** | `questions/service.py:981-984` | ⚠️ 跨学段仍可见（换学段后"旧学段个人题"继续出现） |
| 公共题发布（admin 审核） | 默认取**当前 space 学段** | `admin/AdminReviewPage.tsx:86`、`:108`、`:374` | ✅ 是（但空间学段与题库内容学段不一致时会发到空学段） |

### 2.1 解析路由错配实测（本机，`defaults.json` + `select_route` 真实函数）

```
middle      parse_profile=textbook       -> config_key=k12      reason=first_declared_route primary=edu_mark_agent
high        parse_profile=textbook       -> config_key=k12      reason=first_declared_route primary=edu_mark_agent
college     parse_profile=academic_latex -> config_key=college  reason=stage_tag          primary=cn_doc_parse latex_heavy=True
vocational  parse_profile=textbook       -> config_key=k12      reason=first_declared_route primary=edu_mark_agent
adult       parse_profile=academic_latex -> config_key=k12      reason=first_declared_route primary=edu_mark_agent
```

`parse_routing` 只有 `k12 / exam_scan / college / page_type_overrides`（`defaults.json:120-158`），而 `stage_profiles.*.parse_profile` 是 `textbook / academic_latex`（`:376`、`:385`、`:394`、`:405`、`:416`）。**结论：除 college 外，学段没有参与选路决策；adult（profile 语义上是 college 档）被打到 k12 通道。**

---

## 3. 线上实测（只读，未建/未改任何数据）

| 检查 | 命令（等价） | 结果 |
|---|---|---|
| 登录 | `POST /api/v1/identity/auth/login` | `200`，`platform_role=admin`，`current_space_id=null`（token 不带 space） |
| 我的空间 | `GET /api/v1/identity/spaces` | 1 条：`默认空间 / stage_tag=college / kind=individual / role=owner` |
| 切 space 后读配置 | `POST /identity/auth/switch-space` → `GET /platform/config/{section}` | `scheduler.interval_scale=1.0`、`tutor.max_hint_level=4`、`tutor.solution_view=on_request`、`aqse.difficulty_range=[0.5,0.95]`、`capacity=8/25` → **与 college profile 完全一致（学段确实生效）** |
| 配置接口对学段本身 | `GET /platform/config/stage_tag`、`/question_types`、`/parse_profile` | **全部 `500 internal_error`**（响应模型 `platform/schemas.py:20` 要求 `value: dict`，而这三段是标量/列表） |
| 学段配置表 | `GET /platform/config/stage_profiles` | `200`，键 `adult/college/high/middle/vocational` |
| 题库是否真有该学段题 | `GET /questions/?limit=5` | `200, total=0` |
| 知识点覆盖 | `GET /knowledge/nodes?limit=200` | 10 个节点，**全部 `stage_tag=middle`** |
| DB 直查（只读连接） | `spaces` / `questions` / `knowledge_nodes` / `diagnosis_sessions` / `users` | space 1 条（college）；`questions` **0 行**；`knowledge_nodes` 仅 middle×10；`diagnosis_sessions` 1 条（college）；`users` 仅 admin 1 个 |

> 即：**college 空间的学段配置是对的，但内容（题库/图谱）没有 college 数据**；且线上从未有第二个真实用户走过注册→建 space 流程（`users` 只有 admin）。

---

## 4. 发现的 bug 与静默降级风险

按严重度排序，均带可复核证据。

### S1【P0】"选学段"整链在前端断开，且前后端权限假设不一致

- 注册无学段（`schemas.py:152-157`）、无自动建 space（`service.py:198-218`）、无引导页（全仓无 onboarding）。
- 唯一建空间页被管理员闸门挡住（`AdminGate.tsx:31` + `AdminSpacesPage.tsx:664-669`），无 space 时 `SpaceRequired.tsx:55-63` 只给一句"或先创建一个学习空间"，**没有可点的入口** → 新用户到此为止（只能等邀请）。
- 反差：`POST /identity/spaces` 后端**不做管理员校验**（`api.py:159-178` 仅 `current_identity`；`service.py:377-396` 仅 `_require_user_id`）。所以"能不能建 space"取决于你从哪个入口看。
- 邀请链路同样缺 UI：后端有 `POST /identity/invitations/accept`（`api.py:250-262`），前端无任何调用方。

### S2【P0】学段一旦选错，产品内无法修改，且旧数据立即"消失"

- 前端无 `updateSpace`（`admin/api.ts:104-122`），设置页无学段（`modules/settings/*` 无 `stage` 命中），只能手调 API 或改库。
- 换学段后：本空间 `scope=space` 的题要求 `row.stage_tag == 新学段`（`questions/service.py:975-980`），旧题全部 `stage_mismatch` → 用户看到"题库突然空了"，无迁移、无提示、无恢复入口。

### S3【P1】改学段后配置"半新半旧"，且重启后变成另一套（静默）

`update_space` 换学段时只把**新 profile 里存在的 section** 写进 registry（`service.py:468-470` → `:868-874`），上一学段独有的 section 覆盖**不会被清理**。本机用真实 `ConfigRegistry` + 真实 `defaults.json` 复现（临时脚本，不入库）：

```
=== 1) 建 college 空间 → PATCH stage_tag=high（settings 按新学段重算）===
before: college cap 8  poc 0.92
after : high    cap 8  poc 0.92  scheduler.interval_scale 0.9   ← capacity/scheduler_poc 仍是 college 值
=== 2) 同一 space 重启后（registry 重建、只灌 high settings）===
restart: high   cap 15 poc 0.85  scheduler.interval_scale 0.9    ← capacity 反而变成全局 middle 的 15/40
```

原因链：`high` profile 缺 `capacity`/`scheduler_poc`（`defaults.json:379-386`）→ 运行期残留旧覆盖；重启后缺段回落到 `defaults.json` 的全局段（`scheduler`/`tutor`/`aqse`/`capacity` 的全局值等价于 **middle**，见 `defaults.json:2-6` 与 `:368-419`）。**同一 space 在两个时间点有两套容量/保留率，均无任何告警。**

### S4【P1】学段有两个"真相源"（列 vs settings），可被写成两个不同值

- `create_space` 用 `setdefault("stage_tag", tag)`（`service.py:394-396`）：请求体 `settings.stage_tag` **优先**，可以与 URL/体里的 `stage_tag` 不一致。
- `PATCH` 只传 `settings:{"stage_tag":"high"}`（不传 `stage_tag`）→ 列仍是 `college`，但 `settings`/registry 变成 `high`（`service.py:463-475`，`setdefault` 不覆盖已存在值）。
- 后果：`questions`/`assessment`/`diagnosis` 读**列**（`questions/service.py:244-254`、`assessment/service.py:477-485`、`diagnosis/service.py:558-566`），`selector`/`scheduler`/`tutor`/`ingestion` 读**配置**（`selector.py:254`、`scheduler.py:290`、`tutor/service.py:124`、`options.py:139`）→ 同一请求里"按 college 看题、按 high 选题"。

### S5【P1】学段拼写没有枚举校验，写错即静默降级

- 校验只有正则（`utils.py:60-68`）；前端只有自由文本 + 正则（`AdminSpacesPage.tsx:130-133`、`:388-401`）。
- `stage_tag=middel`：建 space 成功 → `_stage_defaults` 静默回落默认学段，**只打一条 `logger.info`**（`service.py:814-830`）→ 列写 `middel` → 题库按 `middel` 过滤（`questions/service.py:987-1010`）→ **题库永久为空且无报错**。

### S6【P2】占位学段 / `mixed` 无任何用户可见提示

- `vocational`/`adult` 是复制 middle/college 的占位（`defaults.json:397-418`），`_note` 是内部键（`service.py:846-848` 明确跳过 `_` 前缀），**不会**出现在任何 API 响应里；建 space 时也不返回 warning → 用户以为"选了职教/成人"，实际拿到的是复制档 + 错配的 k12 解析路由（§2.1）。
- `mixed` 没有 profile → 静默回落 middle（`service.py:814-830`），同时 `questions.current_stage` **显式跳过** `mixed`（`service.py:253`、`:262`）→ mixed space 调题库直接 `422 stage_context_required`（与 `docs/gap/kernels-tenancy.md:110` 记载一致）。

### S7【P2】管理配置接口读/写不了学段相关段

- `GET /platform/config/{section}` 返回 `ConfigSectionResponse.value: dict[str,Any]`（`platform/schemas.py:20`），`effective()` 原样返回标量（`config_service.py:94-95`）→ `stage_tag`/`question_types`/`parse_profile` 触发响应校验错误 → 线上实测 500。
- `PUT` 同样要求 `value` 是 object（`config_service.py:159-160`）→ 学段段**既读不了也写不了**，只能走 identity 的 `PATCH /spaces/{id}`（而它没有 UI，见 S2）。

### S8【P2】"学段生效"与"内容存在"脱钩（线上即空转）

线上 college 空间配置正确，但 `questions` 表 0 行、`knowledge_nodes` 只有 middle。`demo/seed` 只灌了 middle（`knowledge/seed.py`），没有任何"该学段无题库"的提示 → 用户会认为"系统坏了"而不是"内容没导入"。

### S9【P2】其他一致性缺口

- selector 的 `active_stage_tag` 分支是死代码（`selector.py:251`，`RequestContext` 无此字段），导致 selector 与 questions/assessment 取值口径不同源（见 S4）。
- 知识点图谱默认不限学段（`GraphPage.tsx:45-51`），college 空间首屏展示 middle 树。
- 个人题不看学段（`questions/service.py:981-984`），换学段后旧学段个人题继续出现在错题本。
- 没有任何用例覆盖"改学段"：`tests/modules/test_identity.py` 只覆盖建 space（`:398-533`）与启动回填（`:779-898`），无 PATCH `stage_tag` 的回归。

---

## 5. 最小修复建议（每条 ≤2 行）

1. **补入口**：注册成功页/首登加"选择学段并创建空间"向导（或给 `SpaceRequired` 加"创建空间"按钮 + 路由），使 `POST /spaces` 有普通用户入口。
2. **对齐权限**：明确 `POST /identity/spaces` 是否允许非管理员自助；若允许，删掉 UI 侧 admin-only 假设；若不允许，在 `identity/api.py` 加 `require_platform_admin`。
3. **选项来自配置**：先修 S7（放宽 `value` 类型或在 API 层转 `{"value": ...}`），前端改为拉 `stage_profiles` 渲染下拉，禁用自由文本。
4. **枚举校验**：`validate_stage_tag` 之外，在 `create_space`/`update_space` 校验 tag ∈ `stage_profiles`（或返回 `stage_profile_fallback` warning，禁止纯静默）。
5. **改学段 UI**：补 `updateSpace(id, {stage_tag})` 客户端 + 空间设置表单（owner/admin），保存后 `reloadAuth()` 并提示"影响题库/调度/解析"。
6. **重算配置**：`_sync_space_settings` 前清掉该 space 的旧 section 覆盖（逐段 `clear_override` 或新增 `replace_space_settings`），再按新 profile 全量写入。
7. **单一真相源**：`spaces.stage_tag` 列为准，`create/update` 时禁止 `settings.stage_tag` 覆盖（或校验必须相等，不等返回 422）。
8. **消费点统一**：`selector.active_stage` 改为 identity-first（与 questions/assessment 对齐），删除 `active_stage_tag` 死分支。
9. **解析路由对齐**：给 `parse_routing` 补 `textbook`/`academic_latex` 键，或把 `stage_profiles.*.parse_profile` 改成 `k12`/`exam_scan`/`college`；未知 profile 打 warning 而非取第一条。
10. **占位与空内容显式化**：`vocational`/`adult` 响应带 `provisional: true`，建 space 时前端 toast"暂按 middle 处理"；该学段无题时 Dashboard 明确提示"暂无该学段题库"而非空白列表。

---

## 6. 附：关键文件清单（本次只读范围）

| 层 | 文件 |
|---|---|
| 身份/学段写入 | `backend/app/modules/identity/{schemas,utils,api,service,models,module,README}.py\|md` |
| 配置内核 | `backend/app/kernel/config/{defaults.json,registry.py,settings.py}`、`backend/app/kernel/contracts/context.py` |
| 消费点 | `questions/service.py`、`planning/{selector,scheduler,api,tasks}.py`、`ingestion/{options,pipeline,routing}.py`、`tutor/{service,ladder,prompts}.py`、`assessment/service.py`、`diagnosis/service.py`、`knowledge/{api,service}.py`、`evaluation/{contracts,dataset}.py`、`platform/{api,schemas,config_service}.py` |
| 前端 | `modules/admin/{AdminSpacesPage,AdminGate,api,routes}.tsx\|ts`、`modules/auth/RegisterPage.tsx`、`kernel/ui/SpaceRequired.tsx`、`modules/settings/*`、`modules/graph/GraphPage.tsx`、`modules/admin/AdminReviewPage.tsx` |