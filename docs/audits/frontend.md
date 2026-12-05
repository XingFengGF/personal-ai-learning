# 前端只读审计：个人 AI 学习与成长系统

- 审计日期：2026-12-04
- 审计对象：`frontend/`（React 18.3.1 + TS 5.7.2 + Vite 6.4.6 + react-router-dom 6.30.6），后端对照 `backend/`（FastAPI 0.165.1 / pydantic 2.14.4 / Python 3.12.10）
- 运行环境：Windows，Node v24.15.0，pnpm 11.20.0
- **只读声明**：本次审计未修改任何源码/配置，未部署、未启动 dev/preview 服务、未联网。唯一写入的文件是本报告 `docs/audits/frontend.md`。
- 允许动作与副作用：`pnpm typecheck`、`pnpm build`（生成 `frontend/dist` 构建产物）、`grep/Select-String`、`node --check`、`netstat`、以及用 `uv run python` 静态导出后端路由表（导出文件写在系统临时目录 `%TEMP%`，未落进仓库）。

---

## 0. 结论摘要（先看这一节）

| 结论项 | 判定 | 依据 |
|---|---|---|
| 前端是否真的调用后端（不是纯 mock） | ✅ 是 | `frontend/src` 中所有网络出口都走 `kernel/api/client.ts`，`src/modules/**`（除 `_template`）内 **0 处** mock/setTimeout/硬编码假数据 |
| 页面数量与实际能力 | ✅ 5 个模块真实接后端 | auth / dashboard / questions / practice / settings 各自有 `api.ts` + 页面，均发出真实请求 |
| 前端所有请求 ↔ 后端路由 | ✅ **18 处调用点 / 15 个不同端点全部命中，方法一致，0 个 404** | 见 §2 对照表 |
| `POST /attempts` 会不会 422 | ✅ 不会 | 发送字段 ⊂ 后端 `AttemptCreate` 字段集，且后端 `extra="forbid"` 不触发；必填 6 字段齐全（§3.1） |
| 模块注册是否真实（`import.meta.glob`） | ✅ 真发现 5 个模块，`_template` 被排除 | 构建产物里 glob 映射表恰好 5 个 key，模板特征串 0 处（§1） |
| typecheck / build | ✅ 均通过（exit 0） | §6 |
| PWA | ✅ manifest + sw 均正确引用，`sw.js` 语法通过 | §7 |
| 5173 / 4173 是否有服务在跑 | ✅ 无监听 | §8 |
| **P0 问题（接口对不上导致 404/422）** | **0 个** | §9 |
| P1 问题 | 2 个（登录失败被误判为会话过期；E6 权重展示与实际入账不一致） | §9 |
| P2 问题 | 10 个（长度/上限校验缺口、422 明细不展示、容量接口无重试、死代码等） | §9 |

**一句话结论**：这不是「只有页面和 mock」的壳子——15 个后端端点全部对得上、请求体字段与后端 schema 一致，构建与类型检查都过；问题集中在**错误路径的精细度和少量前端校验/口径不一致**，没有阻断致命的接口级故障。

---

## 1. 模块注册真实性

### 1.1 注册实现

- 唯一的自动发现入口：`frontend/src/kernel/modules/registry.ts:246-249`
  ```ts
  const found = import.meta.glob<ModuleNamespace>(
    ['../../modules/*/index.ts', '!../../modules/_*/index.ts'],
    { eager: true },
  );
  ```
- 目录名提取：`registry.ts:65-69`（`../../modules/auth/index.ts` → `auth`）
- 模块校验：`registry.ts:142-219`（id 必须等于目录名、title 非空、routes 非空且相对、nav.order 有限数字）
- 挂载前缀：私有模块 `/<id>`，公共模块挂根：`registry.ts:222-224`
- 路由去重 + 按 `nav.order` 排序：`registry.ts:279-318`
- 生产构建不白屏：`registry.ts:327-332`（只有 DEV 才把 issues 变成 fatal）

### 1.2 「真的发现了 5 个模块」的构建期证据

Vite 把 `import.meta.glob` 编译成**字面量映射表**，因此构建产物里的 key 就是发现结果。在 `frontend/dist/assets/index-Cr_1Fet3.js` 中检索到的原文：

```
Object.assign({"../../modules/auth/index.ts":ig,"../../modules/dashboard/index.ts":Eg,
"../../modules/practice/index.ts":Kg,"../../modules/questions/index.ts":oy,
"../../modules/settings/index.ts":xy})
```

| 检查项 | 结果 |
|---|---|
| glob 映射表 key 数量 | **5**（auth, dashboard, practice, questions, settings），排序后依次遍历 |
| `_template` 是否出现在映射表 | ❌ 不在（负向 pattern 生效） |
| 产物中 `_template` 字符串出现次数 | **0** |
| 产物中 `__module_name__` / `__ModuleName__` | **0 / 0** |
| 产物中模板假数据 `demo-1` / `这是模板数据` / `listDemoItems` / `DemoItem` | **0 / 0 / 0 / 0** |
| 产物中 `id:"auth" / "dashboard" / "questions" / "practice" / "settings"` | 各 **1** 次；`id:"_template"` **0** 次 |
| nav.order 10 / 20 / 30 / 90 | 各 1 次；`order:900`（模板）**0** 次 |
| `requiresAuth:!1`（即 `false`，只有 auth） | 1 次 |

模块清单（含挂载点与导航顺序）：

| 模块 | 目录 | `requiresAuth` | 挂载点 | nav | 后端数据依赖 |
|---|---|---|---|---|---|
| auth | `src/modules/auth/index.ts` | `false`（公共，不套 Layout） | `/login` `/register` `/logout` | 无 nav | identity |
| dashboard | `src/modules/dashboard/index.ts` | `true` | `/dashboard` | 今日任务 · order 10 | planning + attempts + knowledge |
| questions | `src/modules/questions/index.ts` | `true` | `/questions` `/questions/:questionId` | 题库 · order 20 | questions + knowledge |
| practice | `src/modules/practice/index.ts` | `true` | `/practice` | 练习 · order 30 | questions + attempts + knowledge |
| settings | `src/modules/settings/index.ts` | `true` | `/settings` | 设置 · order 90 | tutor(llm) |

### 1.3 路由与导航确实由 registry 生成（非硬编码）

- 路由树：`frontend/src/App.tsx:57-85`
  - `privateModules` → `{ path: module.id, element: <ModuleOutlet module={module}/>, children: module.routes }`（`App.tsx:61-65`）
  - 公共模块路由扁平挂根、跳过 `index` 路由（`App.tsx:67-70`）
  - `*` → NotFoundPage（`App.tsx:79`）
- `App.tsx` / `kernel/ui/Layout.tsx` 内**没有任何模块 id 硬编码**（`grep 'auth|dashboard|practice|questions|settings'` 只命中 `AuthProvider` 路径与 `requiresAuth` 字段名，不含模块名字符串）。
- 导航条目：`kernel/ui/Layout.tsx:37` `const navItems = registry.navItems;`，桌面 73 行、移动端 150-156 行分别渲染。
- 首页：`App.tsx:40-44` + `registry.ts:322-325` → 第一个有 nav 的私有模块 → `/dashboard`。

### 1.4 产物包含每个模块的特征字符串

| 模块 | 特征串 | 出现次数 |
|---|---|---|
| practice | `本次作答已入账` | 1 |
| practice | `掌握状态变化` | 2 |
| dashboard | `今日概览` | 1 |
| questions | `题库还是空的` | 1 |
| settings | `② 模型选择` | 1 |
| auth | `开发者登录` | 2 |
| auth | `注册成功` | 2 |

---

## 2. 前端请求 ↔ 后端路由对照表（核心）

### 2.1 后端路由的导出方式与说明

任务给的命令 `app.routes` 在本仓库**取不到模块路由**，原因是 FastAPI 0.165.1 把 `include_router` 的结果存成 `_IncludedRouter`（`BaseRoute` 子类，没有 `.path`）。实测：

```
$ cd backend && uv run python -c "from app.main import create_app; ... app.routes ..."
len(app.routes)= 15 with path= 4
[["/docs", ["GET","HEAD"]], ["/docs/oauth2-redirect", ["GET","HEAD"]],
 ["/openapi.json", ["GET","HEAD"]], ["/redoc", ["GET","HEAD"]]]
distinct paths= 4
```

逐个打印类型确认：

```
Route               path=/openapi.json
Route               path=/docs
Route               path=/docs/oauth2-redirect
Route               path=/redoc
_IncludedRouter     path=<no path>      × 11
```

因此按任务预案改用 `app.openapi()` 导出（等价于真实挂载结果，且 `app/main.py:92-93` 明确 `prefix="/api/v1"`）：

```
$ cd backend && uv run python -c "... app.openapi()['paths'] ..."
openapi paths = 104
```

`/api/v1` 全量路由里与本前端相关的部分（`path <TAB> methods`）：

```
/api/v1/attempts                          GET,POST
/api/v1/attempts/states/knowledge         GET
/api/v1/identity/auth/login               POST
/api/v1/identity/auth/me                  GET
/api/v1/identity/auth/refresh             POST
/api/v1/identity/auth/register            POST
/api/v1/identity/auth/switch-space        POST
/api/v1/knowledge/nodes                   GET,POST
/api/v1/planning/capacity/today           GET
/api/v1/planning/tasks/today              GET
/api/v1/questions/                        GET,POST      ← 注意尾斜杠
/api/v1/questions/{question_id}           DELETE,GET,PATCH
/api/v1/tutor/llm/config                  GET,PUT
/api/v1/tutor/llm/models                  GET
```

### 2.2 逐条对照（18 个调用点 / 15 个不同端点）

判定口径：✅ = 方法+路径完全一致；🟡 = 方法或路径不符（含尾斜杠 307）；❌ = 后端不存在。

| # | 前端调用（文件:行号） | 方法 + 前端路径（相对 `/api/v1`） | 后端真实路由（openapi） | 判定 | 调用页面 / 入口 |
|---|---|---|---|---|---|
| 1 | `src/kernel/api/identity.ts:13` | POST `/identity/auth/login` | `/api/v1/identity/auth/login` POST | ✅ | `LoginPage.tsx:52` → `AuthProvider.tsx:164` |
| 2 | `src/kernel/api/identity.ts:17` | POST `/identity/auth/register` | `/api/v1/identity/auth/register` POST（201） | ✅ | `RegisterPage.tsx:43` → `AuthProvider.tsx:172` |
| 3 | `src/kernel/api/identity.ts:21` | GET `/identity/auth/me` | `/api/v1/identity/auth/me` GET | ✅ | `AuthProvider.tsx:75`（启动恢复）/`:83`（切 space 后重读） |
| 4 | `src/kernel/api/identity.ts:25` | POST `/identity/auth/refresh` | `/api/v1/identity/auth/refresh` POST | ✅ | 封装函数**无人调用**；真正刷新在 `client.ts:178`（见 §5 死代码） |
| 5 | `src/kernel/api/identity.ts:29` | POST `/identity/auth/switch-space` | `/api/v1/identity/auth/switch-space` POST | ✅ | `Layout.tsx:50`、`SpaceRequired.tsx:19` → `AuthProvider.tsx:184` |
| 6 | `src/kernel/api/knowledge.ts:15` | GET `/knowledge/nodes` | `/api/v1/knowledge/nodes` GET | ✅ | `useKnowledgeNames.ts:17` ← dashboard / practice / questions 三个页面 |
| 7 | `src/modules/dashboard/api.ts:7` | GET `/planning/tasks/today` | `/api/v1/planning/tasks/today` GET | ✅ | `DashboardPage.tsx:34` |
| 8 | `src/modules/dashboard/api.ts:12` | GET `/attempts/states/knowledge` | `/api/v1/attempts/states/knowledge` GET | ✅ | `DashboardPage.tsx:35` |
| 9 | `src/modules/dashboard/api.ts:30` | GET `/planning/capacity/today` | `/api/v1/planning/capacity/today` GET | ✅ | `DashboardPage.tsx:36` |
| 10 | `src/modules/questions/api.ts:18` | GET `/questions/`（**带**尾斜杠） | `/api/v1/questions/`（`questions/api.py:60` 为 `@router.get("/")`） | ✅ | `QuestionListPage.tsx:33` |
| 11 | `src/modules/questions/api.ts:32` | GET `/questions/{id}` | `/api/v1/questions/{question_id}` GET | ✅ | `QuestionDetailPage.tsx:26` |
| 12 | `src/modules/practice/api.ts:19` | GET `/questions/`（**带**尾斜杠） | `/api/v1/questions/` | ✅ | `PracticePage.tsx:56` |
| 13 | `src/modules/practice/api.ts:24` | GET `/questions/{id}` | `/api/v1/questions/{question_id}` GET | ✅ | `PracticePage.tsx:146` |
| 14 | `src/modules/practice/api.ts:32` | POST `/attempts`（**不带**尾斜杠） | `/api/v1/attempts`（`attempts/api.py:141` 为 `@router.post("")`） | ✅ | `PracticePage.tsx:226`（唯一写入口） |
| 15 | `src/modules/practice/api.ts:37` | GET `/attempts/states/knowledge?knowledge_point_ids=…` | `/api/v1/attempts/states/knowledge` GET | ✅ | `PracticePage.tsx:150-157` |
| 16 | `src/modules/settings/api.ts:76` | GET `/tutor/llm/models?force=` | `/api/v1/tutor/llm/models` GET | ✅ | `SettingsPage.tsx:99` |
| 17 | `src/modules/settings/api.ts:81` | GET `/tutor/llm/config` | `/api/v1/tutor/llm/config` GET | ✅ | `SettingsPage.tsx:91` |
| 18 | `src/modules/settings/api.ts:86` | PUT `/tutor/llm/config` | `/api/v1/tutor/llm/config` PUT | ✅ | `SettingsPage.tsx:140` |

补充说明（都是「对得上」的关键细节）：

- **尾斜杠正是对齐点**：`questions/api.py:60` 用 `@router.get("/")`，所以 `questions/api.ts:18` 与 `practice/api.ts:19` 特意保留 `/questions/`，避免一次 307；反过来 `attempts/api.py:141` 用 `@router.post("")`，所以 `practice/api.ts:32` 明确不加尾斜杠。两处都写对了。
- **基址**：`client.ts:21,31` 默认 `/api/v1`（`VITE_API_BASE_URL` 可覆盖），开发由 `vite.config.ts` 的 `/api` 代理到 `127.0.0.1:8000`；与后端 `main.py:92-93` 的 `/api/v1` 前缀一致。
- **鉴权头**：`client.ts:224-240` 优先 `Authorization: Bearer`，无 token 且有 dev 身份时改发 `X-User-Id/X-Space-Id/X-Role`，与后端 `kernel/http/middleware.py:119-153` 的判定顺序（先 Bearer，后 dev 头，且 `dev_auth_enabled` 默认 True，`settings.py:47`）完全一致。
- **错误信封**：`client.ts:115-146` 解析 `{"error":{code,message,details,request_id}}`，与 `kernel/http/errors.py:38-53` 一致；422 也走同一信封（`errors.py:85-106`，`code=validation_failed`）。
- **space 上下文**：业务端点统一 `Depends(space_guard)`（attempts/planning/questions/knowledge/tutor 全部如此），缺 space 返回 401 `space_required`（`kernel/http/security.py:21-22,38`）；前端 `ModuleOutlet.tsx:39-41` + `SpaceRequired.tsx` 正好兜住这个分支。
- **没有前端调用但后端存在的端点**（不算问题，仅说明前端覆盖面）：`/api/v1/health`、`/_meta/modules`、attempts 列表/更正、planning 其余、tutor sessions 等。
- **没有任何前端调用指向不存在的后端路由**：18/18 ✅。

---

## 3. 请求体逐字段比对

### 3.1 practice · `POST /attempts`（最关键，`extra="forbid"`）

后端：`backend/app/modules/attempts/schemas.py:26-53`，`model_config = ConfigDict(extra="forbid")`（第 29 行）；枚举取值见 `kernel/contracts/evidence.py:22-42`，硬规则见 `modules/attempts/evidence.py:75-118`。
前端实际构造：`frontend/src/modules/practice/PracticePage.tsx:226-236`。

| 后端字段 | 后端定义（文件:行） | 前端是否发送 | 值来源 | 结论 |
|---|---|---|---|---|
| `question_id: UUID` | schemas.py:31 | ✅ 必发 | `question.question_id`（接口返回的 UUID） | ✅ |
| `question_version: int ≥1` | schemas.py:32 | ✅ 必发 | `question.version`（GET 详情返回的当前版本） | ✅ |
| `evidence_type: E1..E6` | schemas.py:33 / evidence.py:22-28 | ✅ 必发 | 下拉 `EVIDENCE_OPTIONS`，6 个值与后端逐一相同（`practice/evidence.ts:12-19`） | ✅ |
| `hint_level_used: L0..L4` | schemas.py:34 / evidence.py:31-36 | ✅ 必发 | 下拉 `HINT_OPTIONS`（`evidence.ts:21-27`） | ✅ |
| `client_attempt_id: UUID` | schemas.py:35 | ✅ 必发 | `newClientAttemptId()`=`crypto.randomUUID()`（`practice/api.ts:43-51`） | ✅ |
| `is_correct: bool` | schemas.py:36 | ✅ 必发 | 自动判分结果或自评（`PracticePage.tsx:188-198`） | ✅ |
| `viewed_solution_before_answer: bool=False` | schemas.py:37 | ✅ 必发 | 勾选框（`PracticePage.tsx:450-458`） | ✅ |
| `duration_ms: int ≥0` | schemas.py:40 | ✅ 必发 | `Math.max(0, Date.now()-startedAt)`，整数 | ✅ |
| `error_type: str ≤64` | schemas.py:48 | ✅ 条件发 | 输入框 `maxLength={64}`（`PracticePage.tsx:468`），仅答错且非空时发送（`:235`） | ✅ |
| `is_retest: bool=False` | schemas.py:38 | 不发（用默认 False） | — | ✅ 合法 |
| `parent_attempt_id` | schemas.py:39 | 不发 | — | ✅ 合法（配合 `is_retest=false`，不会触发 `retest_requires_parent`） |
| `hint_detail` / `parser_confidence` / `external_task_id` / `soft_evidence_weight` / `weight_source` | schemas.py:49-53 | 不发 | — | ✅ 合法（`weight_source` 默认 `v1_prior`，避开 `calibrated_not_available`） |
| `step_records: dict\|null` | schemas.py:41-47 | **从不发送** | — | ⚠️ 合法但见 P1-#2（E6 永远按主观 0.60 记账） |
| 多余字段 | `extra="forbid"` | **无** | — | ✅ 不会 422 |

**硬规则一致性**（前端预纠正 = 后端校验）：

| 后端规则（evidence.py:75-118） | 前端对应 | 结论 |
|---|---|---|
| `hint_level ∈ {L2,L3,L4}` ⇒ `evidence_type` 必须 E3 | `PracticePage.tsx:176-186` 自动锁定 E3 且禁用下拉（`:427`） | ✅ 一致 |
| `viewed_solution=true` ⇒ 不得 E1/E4/E5 | `PracticePage.tsx:181-184` 自动改 E3，并在下拉里 disable 这三项（`:434`） | ✅ 一致 |
| `is_retest=true` ⇒ 必须 `parent_attempt_id` | 前端不置 `is_retest` | ✅ 不会触发 |
| `weight_source=CALIBRATED` 拒绝 | 前端不发 `weight_source` | ✅ 不会触发 |
| `duration_ms < 0` 拒绝 | `Math.max(0, …)` | ✅ 不会触发 |

**响应侧**（practice 读取的字段）也全部存在：`evidence_weight`、`weight_source`（`schemas.py:142-143`）、`metadata.from_cache`、`metadata.knowledge_point_ids`（`service.py:697-700`，`schemas.py:158/187`）。幂等命中 `from_cache=true` 的路径在 `service.py:855/890`。

### 3.2 settings · `PUT /tutor/llm/config`

后端：`backend/app/modules/tutor/schemas.py:56-63`（`LLMConfigRequest`，`_STRICT = extra="forbid"`，第 15 行）；路由 `tutor/api.py:536-592`。
前端：`frontend/src/modules/settings/api.ts:85-90` + 表单转换 `SettingsPage.tsx:48-75`。

| 后端字段 | 约束（schemas.py:59-63） | 前端发送 | 前端校验（SettingsPage.tsx:48-75） | 结论 |
|---|---|---|---|---|
| `model_alias: str` | 1..128 | ✅ | 仅去空格后非空（:49-50），**无 128 上限** | 🟡 超长会 422（P2-#4） |
| `fallback_alias: str\|null` | ≤128 | ✅ | 空串→null，无长度校验 | 🟡 超长会 422 |
| `max_tokens: int\|null` | `>0, ≤100000` | ✅ | 正整数校验（:54-57），**无 100000 上限** | 🟡 超上限会 422（P2-#4） |
| `temperature: float\|null` | 0.0..2.0 | ✅ | 明确校验 0~2（:59-66） | ✅ |
| `enabled: bool` | 默认 true | ✅ | 勾选框 | ✅ |
| 多余字段 | forbid | 无（固定 5 键） | — | ✅ |

响应字段 `LLMConfigResponse`（`tutor/schemas.py:178-193`）与前端 `AiConfigSaveResponse`（`settings/api.ts:60-72`）：`space_id / model_alias / fallback_alias / max_tokens / temperature / enabled / updated_at / warning / base_url / has_api_key / default_model` **全部一致**。
`GET /tutor/llm/config` 的 `LLMConfigOverviewResponse`（`schemas.py:220-239`）与前端 `AiConfigOverview`（`api.ts:34-50`）也逐字段一致（含 `config_present / models_available / available_models / models_reason / models_hint`）。
`warning` 码（`tutor/api.py:564-567` → `gateway_unreachable_validation_skipped` / `gateway_no_models_validation_skipped`）与前端 `SAVE_WARNINGS`（`settings/api.ts:108-113`）键名一致；`unknown_model` 422 的处理在 `SettingsPage.tsx:156-159`。

### 3.3 auth · login / register / refresh / switch-space

| 前端请求（文件:行） | 后端 schema | 字段比对 | 结论 |
|---|---|---|---|
| POST `/identity/auth/login` `{email,password}`（identity.ts:13） | `LoginRequest`（identity/schemas.py:160-164，email 1..320，password 1..128） | 完全一致 | ✅ |
| POST `/identity/auth/register` `{email,password,display_name?}`（identity.ts:17，`RegisterPage.tsx:43-47`） | `RegisterRequest`（schemas.py:152-157，display_name ≤120） | 字段一致；前端密码要求 ≥8（`RegisterPage.tsx:32-35`）但后端只要求 ≥1；display_name 前端**无 120 上限** | ✅ / 🟡 超长 422（P2-#4） |
| POST `/identity/auth/refresh` `{refresh_token}`（`identity.ts:25` 的封装无人调用；实际发请求的是 `client.ts:176-202`） | `RefreshRequest`（schemas.py:167-170） | 一致 | ✅ |
| POST `/identity/auth/switch-space` `{space_id}`（identity.ts:29，`AuthProvider.tsx:81/184`） | `SwitchSpaceRequest`（schemas.py:173-176，`space_id: UUID`） | 一致；前端值来自 `/auth/me` 的 `spaces[].space.space_id` | ✅ |
| 响应 `TokenPair{access_token,refresh_token,token_type,expires_in}` | `TokenOut`（schemas.py:112-118） | 逐字段一致 | ✅ |
| 响应 `MeResponse{user,spaces,current_space_id}` | `MeOut`（schemas.py:121-126） | 一致（`current_space_id` 来自 token claim，`identity/api.py:104`） | ✅ |
| 响应 `User{user_id,email,display_name,is_active,platform_role}` | `UserOut`（schemas.py:19-27） | 一致 | ✅ |

---

## 4. 关键页面行为验证

### 4.1 settings（`SettingsPage.tsx`）

| 要求 | 实现位置 | 判定 |
|---|---|---|
| 模型下拉真的来自 `GET /llm/models` | `SettingsPage.tsx:96-100` 调 `listModels(force)`；`:110-113` 去重成 `modelIds`；`:398-417` 用 `modelIds.map` 渲染 `<option>` | ✅ |
| 刷新 / 绕过缓存 | `:115-118` 用 `forceNext` ref 控制 `force` 参数；`:179-192` 两个按钮 | ✅ |
| 保存调 `PUT /llm/config` | `:124-163` → `saveAiConfig(payload)`（`api.ts:85-90`，走 `request(...,{method:'PUT'})`，因为 client 只封装了 get/post/patch/delete，`client.ts:313-326`） | ✅ |
| 保存成功/警告/失败反馈 | `:141-145`（warning 走 `SAVE_WARNINGS` 映射）、`:147-159`（`unknown_model` 自动强制刷新模型列表） | ✅ |
| 网关不可用时优雅降级 | `:293-304` `available=false` → 展示 `describeModelReason(reason)` + `hint`；`:306-324` 模型列表为空 → EmptyState + 重试；`:418-426` 下拉降级为手填 input | ✅ |
| 非管理员降级 | `:89` 计算 `isAdmin`；`:165` `error.status===403` → 只显示「需要管理员权限」notice（`:207-216`），**:373-380** 表单区只读提示 | ✅ |
| 未连接后端 | `:218-225` `status===0` 时标题变为「未连接后端」 | ✅ |
| 缺口 | `:393` 表单整体依赖 `config.data`——`GET /llm/config` 若 5xx（非 403），管理员看不到表单也就无法保存；但网关不可达时后端仍返回 200（`tutor/api.py:493-533` 不抛错），所以常态可用。记为 P2-#5 | 🟡 |

### 4.2 practice（`PracticePage.tsx`）

| 要求 | 实现位置 | 判定 |
|---|---|---|
| 选题列表 | `:56` `listPracticeQuestions(10)` → `GET /questions/` | ✅ |
| 题目详情 | `:146` `getPracticeQuestion` | ✅ |
| 作答提交 | `:216-251`；字段见 §3.1；`canSubmit` 守卫 `:194-198` | ✅ 无 422 风险 |
| 幂等反馈 | `:241-245` 读 `attempt.metadata.from_cache` | ✅ 与后端 `service.py:697-700` 对齐 |
| 提交后刷新五级状态 | `:240` `setStatesVersion` → `:150-157` 重新拉 `states/knowledge`；`items`+`empty` 合并展示（`:286-291`） | ✅ |
| 三处失败降级 | 题目加载失败 → `ErrorState`（`:265-281`）；提交失败 → toast（`:246-248`）；状态刷新失败 → `ErrorState` + 明确「作答已经入账，状态接口失败不影响证据」（`:592-599`） | ✅ |
| 手填 `question_id` | `:77-86` 任意文本都能提交；后端路径参数是 `UUID`（`questions/api.py:247-249`），非 UUID 会得到 **422 `validation_failed`**，而页面提示文案写的是「后端返回 404」（`:277`） | 🟡 P2-#3 |
| 判分 | `judge.ts:48-84` 只认 `value/values/answer/correct/text` 五个键；后端 `answer` 是自由 `dict`（`questions/schemas.py:70`），全仓库无任何样例数据可校验键名 | 🟡 P2-#6 |

### 4.3 dashboard（`DashboardPage.tsx`）

| 要求 | 实现位置 | 判定 |
|---|---|---|
| 三个接口独立、互不阻塞 | `:34-36` 三个独立 `useAsyncData`（`useAsyncData.ts:58-80` 各自 loading/error/data） | ✅ |
| 任务失败降级 | `:116-124` `ErrorState` + 重试 + 提示 space | ✅ |
| 状态失败降级 | `:184-192` `ErrorState` + 重试 | ✅ |
| 容量失败降级 | `:84-99` 仅把 StatCard 值降为 `—`、hint 换成「配额接口暂不可用（不影响任务列表）」；**无重试按钮** | 🟡 P2-#5 |
| 知识点名称失败 | `useKnowledgeNames.ts:32-34` 回退为 `知识点 xxxxxxxx…` | ✅ 静默降级 |
| 口径 | `:231-237` 明确 E1/E4/E5 才计入独立证据，与 `kernel/contracts/evidence.py:65-68` 一致 | ✅ |

### 4.4 auth（`AuthProvider.tsx` / `client.ts` / `session.ts`）

| 要求 | 实现位置 | 判定 |
|---|---|---|
| 登录后真的保存 token | `AuthProvider.tsx:164-166` `login()` → `setTokens()` → `session.ts:86-97` 写 `localStorage['paigs.session.v1']`（含 `expiresAt`） | ✅ |
| 启动恢复 | `AuthProvider.tsx:101-140`：有会话 → `GET /auth/me`；失败清会话回匿名 | ✅ |
| 自动切 space | `AuthProvider.tsx:79-86`：`current_space_id` 为空且有 space → `switchSpace(first)` → 重读 `/me` | ✅ |
| 手动切 space | `Layout.tsx:46-57` 下拉 → `AuthProvider.switchSpace`（`:182-189`）→ 新 token + 重读 | ✅ |
| 401 刷新闭环 | ① 进入请求前按 `expiresAt` 预刷新（`client.ts:246-259`，`session.ts:108-112` 提前 30s）；② 响应 401 → 只重试一次（`client.ts:283-293`）；③ 刷新用裸 `fetch` 避免递归（`client.ts:176-202`）；④ 单飞去重（`:205-215`）；⑤ 失败 → `notifyUnauthorized()`（`session.ts:125-134`）→ 清 localStorage + 广播 → `AuthProvider.tsx:149-160` 跳 `/login?next=…`；⑥ 登录后 `safeNext()` 只允许站内路径（`LoginPage.tsx:12-16`，防开放重定向） | ✅ 闭环 |
| 登录失败的错误分类 | 后端 401 `invalid_credentials` 也会走到 `client.ts:283-292` 的 `notifyUnauthorized()`（此时无 refresh token），于是全局弹「登录已过期，请重新登录。」并 `navigate('/login')`，与 LoginPage 自己的表单错误并存 | 🟡 P1-#1 |
| 登出 | `AuthProvider.tsx:176-180` 只清本地；后端无 revoke 端点（openapi 104 条里没有 logout/revoke） | 🟡 P2-#8 |
| dev 登录 | `AuthProvider.tsx:191-208` + `session.ts:99-101` 写 dev 身份；`client.ts:234-238` 发三个头；与 `kernel/http/middleware.py:131-145` 对齐；`LoginPage.tsx:68-71` 本地先校验 UUID（对应后端 `invalid_dev_header`，`middleware.py:162-165`） | ✅ |

---

## 5. mock / 占位 / 死代码清单

### 5.1 非模板模块中的 mock —— 0 处

`grep -E 'mock|Mock|MOCK|setTimeout|TODO|FIXME|demo-|假数据|占位' frontend/src` 的全部命中只有 10 条，且**不在**业务模块内：

| 文件:行 | 内容 | 是否 mock |
|---|---|---|
| `kernel/api/client.ts:266` | `window.setTimeout(...)` 请求超时 | 否（真实逻辑） |
| `kernel/ui/Toast.tsx:42` | `setTimeout(() => remove(id), …)` 自动消失 | 否 |
| `kernel/ui/EmptyState.tsx:7` | 注释「图形占位」 | 否 |
| `kernel/ui/Loading.tsx:13` | 注释「加载占位」 | 否 |
| `modules/_template/api.ts:21,29,31-33` | `TODO` + `setTimeout` + 3 条硬编码 demo 数据 | **是**，但在模板里 |
| `modules/_template/__ModuleName__Page.tsx:13` | 注释「占位符」 | 是（模板） |

结论：`src/modules/{auth,dashboard,questions,practice,settings}` 内**没有** `mock`/`setTimeout`/硬编码假数据/`TODO`/`FIXME`。唯一的 mock 在 `_template`（`api.ts:22-32` 的 `listDemoItems`），且已被 `registry.ts:247` 的负向 glob 排除——构建产物里 `listDemoItems` / `demo-1` / `这是模板数据` 均 **0 次**（§1.2）。

### 5.2 死代码（定义存在、无任何调用）

| 文件:行 | 符号 | 证据 |
|---|---|---|
| `src/kernel/api/identity.ts:24-26` | `refresh()` | 全仓 `identityApi.refresh`/`refresh(` 仅命中定义 1 处；真实刷新是 `client.ts:178` 的裸 fetch（重复实现） |
| `src/kernel/api/client.ts:320-322` | `api.patch` | `api.patch` 全文匹配 0 |
| `src/kernel/api/client.ts:323-325` | `api.delete` | `api.delete` 全文匹配 0 |
| `src/kernel/api/client.ts:329-332` | `dropSessionAndNotify()` | 仅定义 1 处；登出走 `session.clearSession` + `AuthProvider` 自己 setState |
| `src/kernel/api/session.ts:137-139` | `invalidateSessionCache()` | 仅定义 1 处（注释称「测试或多标签页同步用」，无调用方） |
| `src/kernel/modules/registry.ts:348-350` | `getModule()` | 仅定义 1 处（`registry.byId` 已够用） |
| `src/kernel/ui/Loading.tsx:24-31` | `InlineLoading` | 仅定义 1 处（页面都用 `LoadingBlock`） |
| `src/modules/practice/judge.ts:48-59` | `export extractExpectedAnswers()` | 只在本文件内部被 `judgeAnswer` 调用，导出无外部消费者（无害） |

另有 2 个「未被前端使用的后端能力」：`GET /api/v1/health`、`GET /api/v1/_meta/modules`（前端 registry 是构建期静态的，不消费后者）。这些不是缺陷，只是覆盖空白。

---

## 6. 构建与类型检查（真实输出）

### 6.1 `pnpm typecheck`

```
$ tsc --noEmit -p tsconfig.json && tsc --noEmit -p tsconfig.node.json
EXITCODE=0
```

无任何诊断输出（`tsconfig.json` 开了 `strict`、`noUnusedLocals`、`noUnusedParameters`、`noUncheckedIndexedAccess`）。

### 6.2 `pnpm build`

```
$ tsc --noEmit -p tsconfig.json && tsc --noEmit -p tsconfig.node.json && vite build
vite v6.4.6 building for production...
transforming...
✓ 84 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   1.26 kB │ gzip:  0.73 kB
dist/assets/index-B-_ELGnf.css   28.18 kB │ gzip:  6.14 kB
dist/assets/index-Cr_1Fet3.js   293.63 kB │ gzip: 94.52 kB
✓ built in 1.05s
EXITCODE=0
```

产物清单（`frontend/dist`）：

```
index.html  1256
manifest.webmanifest  1346
sw.js  2723
assets/index-B-_ELGnf.css  28176
assets/index-Cr_1Fet3.js  293630
icons/icon-192.png  5130
icons/icon-512.png  16237
icons/icon.svg  890
icons/maskable-512.png  12478
```

- ✅ 所有模块被打进**单个** JS chunk（`eager: true` 的必然结果，84 modules → 1 chunk）。V1 可接受；后续模块变多要注意体积。
- ✅ `dist` 里没有 `_template` 相关产物（见 §1.2）。
- ✅ 构建后的 `dist/index.html` 正确注入了 `/assets/index-*.js` 与 `/assets/index-*.css`，并保留了 `manifest`/`icon`/`apple-touch-icon` 的 `<link>`。

---

## 7. PWA

| 检查项 | 位置 | 结果 |
|---|---|---|
| `manifest` 引用 | `frontend/index.html:14` `<link rel="manifest" href="/manifest.webmanifest" />` | ✅ 且在 `dist/index.html` 中原样保留 |
| 图标 | `index.html:15-16`（`icon.svg`、`icon-192.png`）+ `public/icons/*` | ✅ 文件都存在于 `dist/icons/` |
| manifest 内容 | `public/manifest.webmanifest:1-55`（id/name/start_url/scope/display/theme_color/4 个 icon/2 个 shortcut） | ✅ JSON 可解析：`node -e "JSON.parse(...)"` → `manifest JSON OK` |
| SW 注册 | `src/main.tsx:22-27`，仅 `import.meta.env.PROD` 且 `addEventListener('load')` | ✅ 构建产物含 `serviceWorker"in navigator&&window.addEventListener("load",()=>{navigator.serviceWorker.regis…`，路径 `/sw.js` 出现 1 次 |
| 开发态不注册 | 同上（避免干扰 HMR） | ✅ |
| `sw.js` 语法 | `node --check public/sw.js` | ✅ `exit=0` |
| 缓存策略 | `public/sw.js:36-41` 只缓存同源 GET 且排除 `/api/`；`:49-69` 导航 network-first + 离线回落；`:71-83` 静态资源 cache-first | ✅ 作答证据/状态不会被缓存 |
| `sw.js` 是否进产物 | `dist/sw.js` 2723 B（与 `public/sw.js` 同尺寸） | ✅ |

一个提示（不是缺陷）：`sw.js:12` 的 `APP_SHELL` 里不含 `icon-512.png`，但 manifest 引用它——首次离线时 512 图标可能未缓存。影响极小（安装后图标通常已由浏览器缓存）。

---

## 8. 无服务验证

```
$ netstat -ano | Select-String 'LISTENING' | Select-String ':(5173|4173)\s+'
NONE: 5173/4173 not listening
listening_total=75
```

- ✅ **5173（dev）与 4173（preview）均无监听**，全程未启动任何前端服务。
- 后端也未启动（本次只用 `uv run python` 做了 import + 路由导出，不绑定端口）。

---

## 9. 问题清单（按严重度）

### P0（接口对不上 → 404/422）——**0 个**

18 处调用点 / 15 个不同端点，方法+路径 100% 命中；`POST /attempts` 无多余字段、必填齐全，不会因 `extra="forbid"` 或漏字段触发 422。尾斜杠两处（`/questions/` 带、`/attempts` 不带）都和后端装饰器精确对齐。

### P1（错误路径降级不准确 / 数据口径不一致）

**P1-#1 登录失败被当成「会话过期」处理，产生误导性全局提示 + 额外跳转**
- 位置：`frontend/src/kernel/api/client.ts:283-292`（任意 401、无 refresh token 时直接 `notifyUnauthorized()`）；`frontend/src/kernel/auth/AuthProvider.tsx:149-160`（广播后弹「登录已过期，请重新登录。」并 `navigate('/login')`）
- 后果：密码输错时用户同时看到表单错误「邮箱或密码错误（invalid_credentials）」与全局 toast「登录已过期，请重新登录。」；`notifyUnauthorized()` 还会 `clearSession()`，把上一段有效会话一并清掉。
- 建议：登录/注册/刷新这类「无会话端点」的 401 不广播 unauthorized；或按 `code` 白名单排除（`invalid_credentials`、`invalid_dev_header`）。

**P1-#2 E6「项目/实践」展示权重 0.85，实际永远按主观 0.60 入账**
- 位置：前端 `frontend/src/modules/practice/evidence.ts:16`（`E6 … weight: 0.85, hint: '客观判分 0.85；主观自评 0.60'`）、`PracticePage.tsx:226-236`（从不发送 `step_records`）；后端 `backend/app/modules/attempts/evidence.py:43-48`（`is_objective_evidence` 要求 `step_records.objective/auto_graded=true`）、`kernel/contracts/evidence.py:76-85`（非客观 → `E6_SUBJECTIVE_WEIGHT=0.60`）
- 后果：前端无任何入口提交 `objective/auto_graded`，因此选 E6 的显示预期是 0.85 级证据，落库却是 0.60；结果页会显示 `0.600`，与选择框文案冲突。
- 建议：E6 选项文案只写 0.60，或在作答页补一个「客观判分（沙箱/自动判分）」勾选并映射到 `step_records: { objective: true }`。

### P2（体验 / 校验 / 可维护性）

| # | 问题 | 位置 | 说明与建议 |
|---|---|---|---|
| P2-#3 | 手填 `question_id` 非 UUID 时得到 **422**，但页面提示写「后端返回 404」 | `PracticePage.tsx:77-86,277`；`backend/app/modules/questions/api.py:247-249`（`question_id: UUID`） | 前端可复用 `modules/auth/api.ts:14-16` 的 `isUuid()` 先拦；文案改为「格式不对 / 不存在」两种提示 |
| P2-#4 | 长度/上限校验缺口，边界输入会 422 | `SettingsPage.tsx:49-57`（`model_alias` 无 128 上限、`max_tokens` 无 100000 上限）、`SettingsPage.tsx:52-53`（`fallback_alias` 无 128 上限）、`RegisterPage.tsx:27-31`（display_name 无 120 上限） | 与后端 `tutor/schemas.py:59-63`、`identity/schemas.py:157` 对齐即可 |
| P2-#5 | 422 明细不展示，用户只看到「请求参数校验失败（validation_failed）」 | `frontend/src/kernel/api/client.ts:115-146` 只取 `code/message/details`，`ErrorState.tsx:26-30` 只渲染 code/request_id；后端 `kernel/http/errors.py:90-104` 把字段级错误放在 `details.errors[].loc/msg` | 对于 `validation_failed`，从 `details.errors` 拼出字段名 + msg |
| P2-#6 | 自动判分依赖「猜答案键名」，没有契约 | `frontend/src/modules/practice/judge.ts:17-18,48-59`；后端 `questions/schemas.py:70`（`answer: dict[str, Any]` 无约束），仓库内 0 条样例数据 | 建议在 `docs/CONTRACTS.md` 固化 `answer` 形状（如 `{"value": …}`）；否则题库换个键名就静默退化成「全人工自评」 |
| P2-#7 | 刷新令牌时网络失败 → 直接强制登出 | `client.ts:176-202`（`performRefresh` 用 `catch { return false }`，不区分 401 与网络错误）→ `:283-292` 清会话 | 网络类失败（status 0）应保留会话并提示重试 |
| P2-#8 | 登出不撤销 token | `AuthProvider.tsx:176-180` 只清 localStorage；后端 104 条路由中无 logout/revoke | 若安全要求高，需后端补撤销/黑名单；否则在文档里说明 refresh token 到期自然失效 |
| P2-#9 | 容量接口失败只降级为一行提示，无重试 | `DashboardPage.tsx:84-99` | 与另两个接口一致，给个「重试」入口 |
| P2-#10 | 知识点名称只取前 200 条 | `kernel/hooks/useKnowledgeNames.ts:17`（`limit: 200`，正好等于后端上限 `knowledge/api.py:111` 的 `le=200`） | 节点 >200 时部分显示「知识点 xxxxxxxx…」，可做分页拉全或按需查名 |
| P2-#11 | 死代码 8 处 | 见 §5.2 | 清理 `identity.refresh`、`api.patch/delete`、`dropSessionAndNotify`、`invalidateSessionCache`、`getModule`、`InlineLoading`，减少「看起来有两条刷新链路」的误解 |
| P2-#12 | 404 页/未知路由 | `App.tsx:79` `path:'*'` → NotFoundPage；私有模块内未知子路由也落到这里 | 体验可接受，仅记录 |

---

## 10. 局限与未验证项（诚实边界）

1. **无运行时验证**：本次禁止起 dev/preview 服务、禁止联网，因此没有真实浏览器里的网络面板证据。「是否真的发出请求」由**静态调用链**（页面 → `api.ts` → `client.ts` → `fetch`）＋**构建产物包含全部调用串**＋**后端路由存在性**三方交叉确认，而不是抓包。
2. **「模块校验全部通过」是静态推演**：构建产物里 glob 映射表有 5 个 key，但 `toModule` 的运行时结果无法在无浏览器环境下直接观测。本文用「逐模块核对 `registry.ts:142-219` 的 5 条校验规则」替代（每个模块的 id 等于目录名、title 非空、routes 非空且路径不以 `/` 开头、nav.order 为有限数字），并已确认构建产物含全部 5 个 `id:"…"`。
3. **后端路由以 `app.openapi()` 为准**：`app.routes` 因 FastAPI 0.165.1 的 `_IncludedRouter` 参考不到（§2.1）。`openapi()` 会漏掉 `include_in_schema=False` 的路由，但前端用到的 15 条全部出现，故不影响结论。
4. **未验证业务正确性**：例如 Beta 后验计算、调度器配额逻辑、网关模型发现——这些属于后端审计范围，本文只验证「请求打得到、字段对得上、失败能降级」。
5. **未验证认证后真实数据流**：没有可用账号/space，`GET /auth/me` 之后的分支（自动切 space、角色判定）是读代码确认的，未做端到端联调。
6. **`docs/audits/` 目录为本次新建**；`docs/` 下原有 13 个文档未改动。

---

## 附录：本次使用的命令（可直接复现）

```powershell
# 类型检查 / 构建
cd frontend; cmd /c "pnpm typecheck 2>&1 & echo EXITCODE=%ERRORLEVEL%"
cd frontend; cmd /c "pnpm build 2>&1 & echo EXITCODE=%ERRORLEVEL%"

# glob 发现结果（构建产物内的字面量映射表）
cd frontend/dist
$js = Get-Content assets\index-Cr_1Fet3.js -Raw -Encoding UTF8
[regex]::Matches($js, 'modules/[a-z_]+/index\.ts') | % { $_.Value } | Sort-Object -Unique
foreach ($p in @('_template','__module_name__','listDemoItems','demo-1','这是模板数据')) {
  "{0} -> {1}" -f $p, ([regex]::Matches($js, [regex]::Escape($p))).Count
}

# 后端路由（app.routes 取不到 _IncludedRouter，改用 openapi）
cd backend; $env:PYTHONIOENCODING="utf-8"
uv run python -c "from app.main import create_app; import json; app=create_app(); print(json.dumps({p: sorted(m) for p,m in app.openapi()['paths'].items()}, ensure_ascii=False))"

# PWA
cd frontend; node --check public/sw.js; node -e "JSON.parse(require('fs').readFileSync('public/manifest.webmanifest','utf8'));console.log('manifest JSON OK')"

# 端口
netstat -ano | Select-String 'LISTENING' | Select-String ':(5173|4173)\s+'
```