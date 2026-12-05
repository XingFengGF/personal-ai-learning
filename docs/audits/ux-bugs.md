# UX / 断头路审计：以「全新用户第一次使用」为视角

- 审计类型：**只读**（未改任何代码、未做 git 操作；唯一写入 = 本文件）
- 仓库：`E:\个人ai学习与成长系统项目`
- 线上：`http://192.168.4.1:8084`（nginx）→ `127.0.0.1:8000`（FastAPI），部署目录 `/opt/personal-ai-learning`
- 审计时间：2026-12-05 23:31–23:50（Asia/Shanghai）
- 方法：`ops_grep` / `read` 静态读码（带行号）；`ssh -i ~/.ssh/pi_fleet_ed25519 post@192.168.4.1` + `curl` 做**只读**验证（仅 GET；另用了与前端登录流程完全一致的 `POST /identity/auth/login` + `/auth/switch-space` 建立会话，未执行任何 PUT/DELETE/业务 POST，未建/改任何数据，未打印口令）
- 视角：假设我是一个**刚从别人那里拿到网址**的人，没有 space、没有题、不认识管理员
- **并发编辑提示**：本批次有其他 agent 在同时改仓库（审计期间 `backend/app/modules/platform/schemas.py`、`identity/service.py`、`kernel/config/defaults.json` 的 mtime 落在 23:37–23:40，并新增了 `docs/audits/oss-utilization.md`）。本报告所有行号以我读码/curl 的时刻为准；若与当前文件差几行，请用函数名/字段名等锚点重新 `grep -n` 定位，不要按行号硬改。

> 与历史审计的关系（避免重复计入）：
> - `docs/audits/backend-core.md` 的「注册 → 激活 → 登录」是**接口级**验证（`POST /identity/admin/users/{id}/activate` 200），本次不推翻它；本报告指出的是**前端没有任何调用该接口的入口**。
> - `docs/audits/frontend.md` 的 P1/P2（登录失败误判为会话过期、权重展示、422 明细）均已在代码里看到修复与防御，本次不再计。
> - `docs/audits/stage-selection.md`（同批次）已深挖 `stage_tag` 写入/消费链路。本报告在「建空间 / 选学段」上与其重叠，**不重复展开**，只补它没覆盖的一环：**管理员本人也被 `requiresSpace` 挡在创建页外**（见 UX-P0-2）。重叠处均显式标注。

---

## ① 结论摘要

| 严重度 | 条数 | 一句话 |
|---|---|---|
| **P0** | **2** | 注册后的账号没有任何「激活」入口；没有 space 的人（含平台管理员本人）没有任何可点的「创建空间」入口 —— 两条都是**完全走不下去**的死路 |
| **P1** | **5** | 练习页选择题只显示字母不显示选项文本（选择题实际无法作答）；邀请接受无 UI；拍照上传不发起解析（图片永久 pending）；登出不撤销令牌；默认学段零内容且无提示 |
| **P2** | **10** | 导航不按角色过滤、nav.order 撞号、移动端底栏 13 项横滚、429 无提示/不读 `Retry-After`、空态文案让你「去导入」却没链接、兼容层死代码、文档分页无 `total`、跨设备会话丢失、线上部署落后仓库（`config/stage_tag` 500）、登录后自动切空间失败时状态不一致 |

**一句话**：后端契约与前端调用**基本对得上**（本次抽查 13 个模块的 GET 全部 200、字段名一致、分页统一 `limit/offset`），真正的断点在**「账号生命周期的两端」**——怎么被激活、怎么拿到第一个 space——以及**练习页的选项渲染**、**拍照链路**这两处功能性断头路。

线上实测的「空」是这次审计最重要的背景（见 §⑤ 证据）：`questions` 0 题、`attempts` 0 条、`planning` 全空、`knowledge_nodes` 只有 `middle` 10 个而 space 学段是 `college`。所以「首屏能不能引导人」不是锦上添花，而是**唯一的内容来源**。

### ①.1 必查清单逐项结论（通 / 断 / 半通）

| # | 检查项 | 结论 | 一句话 + 证据指针 |
|---|---|---|---|
| 1 | 注册 → 激活 → 登录 → 建空间 → 选学段 → 首屏 | **断** | 注册/登录/首屏通；**激活无入口**（UX-P0-1）、**建空间无入口且管理员也死锁**（UX-P0-2）、`stage_tag` 只是自由文本输入框（`AdminSpacesPage.tsx:387-401`，另见 `stage-selection.md` §1 第 5–6 行） |
| 2 | 前端调用 vs 后端契约（13 模块） | **通**（1 处半通） | §④ 15 行逐项比对：路径/方法/字段名全一致，分页统一 `limit/offset`（`page_size`/`page=` 命中 0）；只有 `ingestion/documents` 的 `count` 语义不一致（UX-P2-7） |
| 3 | 前端「猜字段」（answer / options 形态） | **半通（安全降级）** | `judge.ts:17-18` 猜 `value/values/answer/correct` → 取不到就降级为「自评」，不误判成对错；**真问题是选项文本被丢弃**（UX-P1-1）：dict/list 三态在 practice 与 questions/assessment 之间处理不一致 |
| 4 | 登出是否撤销 token | **断（本地通、服务端断）** | 本地 `localStorage` 清干净（`session.ts:103-105`），但**没有 `/auth/logout`**，refresh token 7 天内仍可续期（UX-P1-4） |
| 5 | 401 / 403 / 422 / 429 表现 | **401 通 / 403 通 / 422 通 / 429 半通** | 401：refresh 一次→被拒才登出并带 `?next=`（`client.ts:375-396`）；403：`AdminGate`、`membersForbidden`、`settings forbidden` 都有专门说明；422：`details.errors[]` 摊平成字段级文案（`ErrorState.tsx:34-42`）；**429 只显示后端消息，不读 `Retry-After`、无倒计时**（UX-P2-4） |
| 6 | 移动端 / 弱网（IndexedDB 队列、拍照校验） | **半通** | 队列实现完整（主键=幂等键、跨 space/跨用户跳过、4xx 标 blocked 不丢、408/429/5xx 重试，`queue.ts:120-150,391-463`）；**重放只在练习页挂载时发生**（`offline.ts:11-14`）；拍照的 20MB / JPEG-PNG 前置校验与文案是通（`photo.ts:105-135`），但**上传后不发起解析**（UX-P1-3） |
| 7 | 死链接 / 空白页（13 路由） | **通** | 线上共 curl 了 26 条路径（25 条真实路由 + `/nope` 反例），全部 200，但**这是 nginx SPA 回退、不构成证据**（`/nope` 也 200）；按代码核对：13 个 `routes.tsx` 全部绑定真实组件，无 `TODO`/`return null`/「未实现」页，未知路径落 `NotFoundPage` |
| 8 | 导航顺序 / 权限过滤 | **半通** | 顺序由 `nav.order` 生成但**撞号**（30/30、90/90 → UX-P2-2）；**完全没有角色过滤**（`registry.ts:305-306`），非 admin 能看到「管理」并落到「需要管理员」说明页（不是 403/空白 → UX-P2-1）；移动端底栏 13 项横滚（UX-P2-3） |

---

## ② 新用户旅程断点表

| # | 环节 | 期望 | 实测/读码结论 | 判定 | 证据 |
|---|---|---|---|---|---|
| 1 | 打开站点 `/` | 落地页 | `/` → `registry.homePath` → `/dashboard` → 未登录被 `ModuleOutlet` 重定向到 `/login?next=/dashboard` | **通** | `frontend/src/App.tsx:40-44`、`kernel/modules/registry.ts:322-325`、`kernel/modules/ModuleOutlet.tsx:34-37` |
| 2 | 有没有注册页 | 有 | 有；登录页底部有「还没有账号？注册（注册后需管理员激活）」 | **通** | `modules/auth/routes.tsx:7-11`、`modules/auth/LoginPage.tsx:157-160` |
| 3 | 注册提交 | 201 + 明确提示 | 后端 `is_active=false`；前端成功页明写「账号默认 `is_active=false`，需要管理员手动激活后才能登录」 | **通** | `backend/app/modules/identity/api.py:81-94`、`identity/service.py:190-220`（`is_active` 赋值在 `:212`）、`modules/auth/RegisterPage.tsx:64-85` |
| 4 | 注册后「等待激活」提示 | 有 | 有，且提示「联系空间 owner / 平台管理员激活账号」 | **通** | `RegisterPage.tsx:72-81` |
| 5 | **激活入口** | 管理员点点就能激活 | **前端零入口**：admin 模块只有 3 个页面（概览/贡献审核/空间与成员），没有用户管理；`admin/users` 只被用来把 id 渲染成人名。CLI 也只有 `scripts/create_admin.py`（只管平台管理员本人） | **断** | `modules/admin/routes.tsx:16-20`、`modules/admin/AdminOverviewPage.tsx:33-54`、`modules/admin/api.ts:228-234`、`backend/app/modules/identity/api.py:284-312` |
| 6 | 未激活时登录 | 明确报错不误导 | 403 `account_inactive`「账号尚未激活，请联系管理员」，登录页就地展示 | **通** | `identity/service.py:250-258`（raise 在 `:256`）、`modules/auth/LoginPage.tsx:55-57` |
| 7 | 激活后登录 | 进入应用 | 200，`current_space_id=null`，前端自动 `switch-space` 到第一个 space | **通** | `kernel/auth/AuthProvider.tsx:80-108`；线上实测见 §⑤ |
| 8 | **建空间（普通用户）** | 有入口 | 唯一建空间表单在 `/admin/spaces`，被 `AdminGate`（`platform_role==='admin'`）挡住；`SpaceRequired` 文案说「或先创建一个学习空间」但**没有按钮/链接** | **断** | `modules/admin/AdminSpacesPage.tsx:664-669`、`modules/admin/AdminGate.tsx:31`、`kernel/ui/SpaceRequired.tsx:55-64` |
| 9 | 建空间（管理员本人，空库首装） | 能 bootstrap | admin 模块 `requiresSpace: true` → 没有 space 时连 `/admin/spaces` 都渲染成「需要一个学习空间」。**没有任何角色能创建第一个 space** | **断** | `modules/admin/index.ts:20-21`、`ModuleOutlet.tsx:39-41`、`SpaceRequired.tsx:26-33` |
| 10 | 建空间表单的 `stage_tag` | 有该字段 | 有，但只是**自由文本 input**（placeholder「例如 middle / college」+ 前端正则），没有枚举、没有「该学段有无内容」提示 | **半通** | `AdminSpacesPage.tsx:387-401`、`:130-133`、`:137` |
| 11 | 首屏（有 space，但库是空的） | 空态给下一步 | dashboard 有 3 个带链接的空态（今日任务→自由练习、知识点状态→去做第一题）；但「今日任务空」的真实原因是**没有题→调度器不产任务**，页面没说这一层 | **半通** | `modules/dashboard/DashboardPage.tsx:137-148`、`:205-216`；线上 `GET /planning/tasks/today → []` |
| 12 | 首屏 → 练习 | 能选到题 | 题库 0 题 → 练习页空态；空态文案「先去题库导入题目」但**没有链接/按钮** | **半通** | `modules/practice/PracticePage.tsx:267-273` |
| 13 | 被邀请加入（绕过建空间） | 点链接接受 | 后端有 `POST /identity/invitations/accept`；前端**零调用方**，管理页自己写着「当前前端暂无接受入口」 | **断** | `AdminSpacesPage.tsx:634-638`、`backend/.../identity/api.py:250-262` |

---

## ③ 逐条 bug 清单（按严重度）

> 判定口径：**确认的 bug** = 代码可复核 + 行为可推导；**疑似** = 条件触发、未能线上复现；**设计如此** = 代码/文档明确如此设计，只是体验差。

### === P0（完全走不下去）===

#### UX-P0-1 注册后的账号没有任何「激活」入口，新用户永久卡在登录之前

- **类型**：确认的 bug（产品链路缺失）
- **现象**：注册成功 → 提示「需要管理员激活」→ 管理员登录后，`/admin` 里只有「贡献审核 / 空间与成员 / 待确认事项」，**没有任何「用户」相关页面或按钮**；想激活只能手搓 `curl POST /api/v1/identity/admin/users/{id}/activate` 或改库。
- **复现步骤**：
  1. 打开 `http://192.168.4.1:8084/register` 注册一个账号（线上 `GET /identity/admin/users` 只有 admin 1 条，见 §⑤）。
  2. 用 `admin@local.lan` 登录 → 侧边栏「管理」→ 概览 / 贡献审核 / 空间与成员，逐页找「待激活用户」→ 无。
  3. 用新账号登录 → 403 `account_inactive`，无路可走。
- **证据**：
  - `frontend/src/modules/admin/routes.tsx:16-20`：只有 `index` / `review` / `spaces` 三个路由。
  - `frontend/src/modules/admin/AdminOverviewPage.tsx:33-54`：`QUICK_LINKS` 四条，无用户管理。
  - `frontend/src/modules/admin/api.ts:228-234`：admin 模块对 `admin/users` 的唯一用法是 `limit/offset` 拉列表渲染人名；**全仓没有** `/activate`、`/deactivate` 的调用（`grep 'activate' frontend/src` 命中 0）。
  - 后端能力是齐的：`backend/app/modules/identity/api.py:284-297`（列表）、`:300-312`（activate）、`:315-327`（deactivate）。
  - CLI 不救场：`backend/scripts/create_admin.py:1-24` 只负责「创建/提升**唯一的平台管理员**」，没有普通用户激活命令；且 `users` 上有「最多一个 admin」的部分唯一索引，所以能激活别人的只有这一个账号。
- **影响面**：**100% 的新注册用户**（除被邀请者外）无法进入系统；这也是线上至今只有 1 个真实账号的可能原因之一（见 §⑤）。
- **修复建议（1–2 句）**：在 admin 模块加第 4 个页面/区块「用户」，`GET /identity/admin/users?status=pending` 列表 + 每行「激活 / 停用」按钮（接口已经存在，纯前端工作）；同时把概览页统计从「待审核贡献 / 待确认」补一条「待激活用户」。

#### UX-P0-2 没有 space 的人（**包括平台管理员本人**）没有任何可点的「创建空间」入口 —— 空库首装是死锁

- **类型**：确认的 bug（与 `docs/audits/stage-selection.md` §4-S1 同一根因，本条补它未覆盖的一环）
- **现象**：唯一能建空间的页面 `/admin/spaces` 同时满足两个前置：①`AdminGate` 要求 `platform_role==='admin'`；②**整个 admin 模块 `requiresSpace: true`**，没有 space 时先被 `ModuleOutlet` 换成「需要一个学习空间」。而 `SpaceRequired` 那句「或先创建一个学习空间」后面没有任何可点元素。于是：普通用户点不到；管理员在空库时也点不到。
- **复现步骤**：
  1. 新装一套（或清空 `spaces` / `space_memberships`）后，用平台管理员登录。
  2. 访问 `/dashboard` → 看到「需要一个学习空间」。
  3. 想自救，访问 `/admin/spaces` → **还是**「需要一个学习空间」（`requiresSpace` 先于 admin 页渲染）。
  4. 页面上唯一能给的是「请联系空间 owner 邀请你加入」——但 owner 就是你，而你没有 space。
- **证据**：
  - `frontend/src/modules/admin/index.ts:20-21`：`requiresAuth: true, requiresSpace: true`。
  - `frontend/src/kernel/modules/ModuleOutlet.tsx:39-41`：`requiresSpace && !currentSpaceId` → 渲染 `SpaceRequired`，**根本不会渲染 admin 页面**。
  - `frontend/src/kernel/ui/SpaceRequired.tsx:55-64`：只有文案，无按钮/链接（`:35-54` 的列表只列「已有」space）。
  - 后端**允许**任意已激活用户建 space：`backend/app/modules/identity/api.py:159-178` 只依赖 `current_identity`；`service.py:379-399` 只校验 `_require_user_id` —— 也就是说这是**前端把入口关掉了**，不是后端不给。
- **影响面**：所有首装部署、所有没有 space 的新账号（含唯一的管理员）、所有 space 被删除/退出后的账号。线上当前能用，**只是因为 seed 已经塞了一个 `默认空间` 并给了 admin owner**（§⑤）。
- **修复建议**：①`admin` 模块拆成 `requiresSpace:false` 的「平台管理」与需要 space 的「空间管理」两段，或对 `spaces` 页单独放行；②`SpaceRequired` 增加「创建学习空间」按钮 + 表单（`stage_tag` 下拉）；③在 `identity/api.py:159-178` 明确是否允许非管理员自助建 space 并把权限写进 UI 注释（现在前后端假设相反）。

---

### === P1（关键流程可用性受损）===

#### UX-P1-1 练习页选择题只渲染选项**字母**、不渲染选项文本 → 选择题实际上无法作答

- **类型**：确认的 bug（跨模块渲染口径不一致）
- **现象**：带选项的题在练习页只出现一排 `A B C D` 按钮（点一下把字母填进输入框），**看不到每个字母对应的内容**；而题干里通常不含选项文本（选项是独立字段）。同样的题在「题库详情」和「测评」里都能看到完整选项文本。
- **复现步骤**：题库导入一道 `options: ["A. -2","B. 2","C. 8","D. -8"]`（导入表单/示例 JSON 都是这种写法）→ 练习页点「练这道」→ 选项区只有 `A B C D`。
- **证据**：
  - `frontend/src/modules/practice/PracticePage.tsx:426-440`：只取 `key`（`'key' in item ? item.key : String.fromCharCode(65+index)` / `Object.keys(raw)`），**丢弃 label/text**。
  - `PracticePage.tsx:594-611`：渲染的就是 `<button>{key}</button>`，没有 label。
  - 对照实现（说明是「漏用」而非设计）：`modules/questions/format.ts:36-61` 的 `normalizeOptions()` 返回 `{key,label}`；`modules/assessment/format.ts:86-120` 的 `readOptions()` 返回 `{key,text}`，`AssessmentRunnerPage.tsx:270,561` 用它渲染完整选项。
  - 导入格式来源：`modules/questions/importPayload.ts:112-128`（`A. 文本` → `{key:'A', label:'文本'}`）。
- **影响面**：所有选择题的练习/复测路径；用户只能靠猜或去别的模块看选项。判分侧也会连坐（用户填的字母 vs 期望值不在同一语义层，见 §④「猜字段」）。
- **修复建议**：练习页改用 `normalizeOptions(question.options)`（或把该函数下沉到 kernel），按钮渲染 `A. -2`，点击仍填 `key`；同时把「可选答案（点击填入）」改成「选项」。

#### UX-P1-2 被邀请人没有任何接受邀请的入口（邀请 = 断头路）

- **类型**：确认的 bug
- **现象**：owner 能生成邀请 token，但对方拿到 token 后**在界面上无处可输**。管理员页面自己把这件事写在提示里：「对方用 `POST /identity/invitations/accept` 接受（当前前端暂无接受入口）」。
- **复现步骤**：`/admin/spaces` → 选空间 → 邀请成员（填邮箱/角色）→ 复制 token → 把 token 给对方 → 对方在站内找不到任何「接受邀请」页面（`grep invitations frontend/src` 只有这一行提示文案）。
- **证据**：`frontend/src/modules/admin/AdminSpacesPage.tsx:634-638`；后端 `backend/app/modules/identity/api.py:250-262`。
- **影响面**：多用户协作路径完全不可用；新用户唯一的「被带进来」通道也断了（与 UX-P0-2 叠加后，普通用户**没有任何**进入产品的路径）。
- **修复建议**：加 `/invitations/accept?token=...` 公共路由（`requiresAuth:false` 的 auth 模块最合适），或注册页加「我有邀请码」字段，注册后直接接受并建 membership；token 用完后提示「已加入 XXX 空间」。

#### UX-P1-3 「拍照 / 选图」只创建文档、不发起解析，图片文档永远停在 `pending`，而 toast 说「解析完成后可在知识库查看」

- **类型**：确认的 bug（功能承诺与实现不符）
- **现象**：练习页/知识库外的拍照入口上传成功后只弹「已上传，解析完成后可在知识库查看」，但**没有任何代码去 `POST /ingestion/documents/{id}/parse`**；知识库页只在**自己上传**时自动发起解析，对已存在的 pending 文档没有「开始解析」按钮（只有失败后的「重试解析」）。默认解析通道又是文本通道，图片本身也不在本地通道能力范围内。结果：这张图永远是「待解析」，用户回到知识库只看到一条 pending 记录。
- **复现步骤**：`/practice` → 「📷 拍照上传纸质题」→ 选一张 jpg → toast 成功 → 打开 `/library` → 文档状态 `pending`，无任何可点的「开始解析」。
- **证据**：
  - `frontend/src/modules/practice/photo.ts:137-150`：`uploadPhoto()` 只调 `createIngestionDocument()`；`:137` 注释「解析任务由知识库侧发起」。
  - `frontend/src/modules/practice/PhotoCapture.tsx:44-51`：成功后没有任何 parse 调用，toast 文案却承诺「解析完成后可在知识库查看」。
  - 后端 `POST /documents` **不会**自动入队解析：`backend/app/modules/ingestion/api.py:251-273`（只 `pipeline.create_document`）；入队仅发生在 `:305-341` 的 `/documents/{id}/parse`。
  - 知识库侧的自动解析只覆盖「本页上传」：`frontend/src/modules/library/LibraryPage.tsx:159-166`。
  - 本地解析通道只吃文本：`frontend/src/modules/library/upload.ts:1-9`（注释明写 PDF/Word/图片需要外部通道，默认未启用）；线上 `GET /ingestion/parse/config` 显示 `page_type_overrides.photo.primary=general_vl`（§⑤），该通道是否真的配置了凭据本次未验证（见 §⑥ 第 4 行）。
- **影响面**：纸质题拍照（移动端主打场景）100% 无产出；用户会以为「上传成功了但系统没反应」。
- **修复建议**：`uploadPhoto()` 成功后立刻 `submitParse(document.id)` 并按 `useParseTaskPolling` 轮询（复用 library 的实现）；如果该 space 没有图片解析通道（`GET /parse/config` 里 photo 主通道不可用），上传前就把按钮置灰并说明「当前空间未启用图片解析」。

#### UX-P1-4 登出只清本地，服务端 refresh token 仍可续期 7 天（没有 `/auth/logout`）

- **类型**：确认的 bug（安全/体验，共用设备场景）
- **现象**：点「退出登录」后本地 `localStorage['paigs.session.v1']` 被删（这部分是对的），但**后端没有撤销端点**：`grep '@router' identity/api.py` 里没有 logout/revoke；`refresh` 只在自己轮换时把旧 jti 置 `revoked_at`。也就是说：登出前泄露/复制的 refresh token 在 7 天内仍可换取新 access token；同一浏览器「登出→换账号」后，旧 token 依然有效。
- **复现步骤**（静态可证）：登出 → 用登出前抓到的 `refresh_token` 调 `POST /api/v1/identity/auth/refresh` → 200 新 token（本次未执行，避免写库；链路见 `service.py:294-334`）。
- **证据**：`frontend/src/kernel/auth/AuthProvider.tsx:185-189`（`logout()` 只有 `clearSession()` + `setState` + `navigate`）；`frontend/src/kernel/api/session.ts:103-105`（`clearSession`）；后端 `identity/api.py:110-114` 只有 refresh、`:315-327` 的 deactivate 才会吊销 refresh；`service.py:329-334` 的轮换逻辑（`row.revoked_at = now` 在 `:331`）。
- **影响面**：共用电脑/手机、令牌被日志或代理记录、账号被临时借出等场景；与「evidence 只在本地」的产品承诺不冲突但属于会话卫生问题。
- **修复建议**：加 `POST /identity/auth/logout`（body 带 refresh_token，置 `revoked_at=now()`，幂等返回 204）；前端 `logout()` 改成先尽力调用（失败不阻塞）再清本地。

#### UX-P1-5 线上默认学段（college）零内容，首屏全部空态，且没有任何「这个学段没有内容」的提示

- **类型**：确认的 bug（内容态与学段脱钩；与 `stage-selection.md` §4-S8 重叠）
- **现象**：默认空间 `college`，但 `questions` 0 题、`attempts` 0 条、`planning` 全空，`knowledge_nodes` 10 个**全是 `middle`**。于是：今日任务空（调度器无题可排）、练习空、测评创建会 422 `insufficient_questions`、知识图谱按当前学段筛出来 0 个节点、报告全 0。用户看到的是「一整套空系统」，而不是「你去导一批题」。
- **复现步骤**：见 §⑤ 的只读探测（`GET /questions/?limit=3 → total:0`、`GET /knowledge/graph/tree?stage_tag=college → total:0`、`GET /knowledge/graph/stats → by_stage {"middle":10}`）。
- **证据**：§⑤ 全部响应；`backend/app/knowledge/seed.py` 只灌 middle（见 `stage-selection.md` §3）；前端空态文案只谈「没导入题」，不谈「学段不匹配」：`PracticePage.tsx:267-273`、`GraphPage.tsx:308-331`、`DashboardPage.tsx:137-148`。
- **影响面**：每一个新建的 `college` 空间（默认建议值之一）首屏全空；用户无法区分「系统坏了」和「还没导入内容」。
- **修复建议**：`space.stage_tag` 与知识图谱/题库实际学段不一致时，在 dashboard 顶部给一条可关掉的横幅（「当前空间学段 college 暂无内容，已为你显示 middle 知识点 / 去导入题目」）；并把 seed 改成与默认空间学段一致，或在建空间时把 `stage_tag` 的默认值设成「有内容的那个学段」。

---

### === P2（体验/一致性）===

#### UX-P2-1 导航不按角色过滤：普通用户也能看到「管理」入口

- **现象**：侧边栏 13 项对所有人都一样，非管理员点「管理」看到的是 `AdminGate` 的「需要管理员」说明页（不是 403、也不是空白 —— 这点做得对，但入口本不该出现）。
- **证据**：`frontend/src/kernel/modules/registry.ts:305-306`（`navItems` 只过滤 `nav` 存在/未 hidden/非公共模块，**没有角色维度**）；`frontend/src/kernel/ui/Nav.tsx:35-46` 直接全量渲染；`modules/admin/index.ts:18` 的 `nav` 没带任何权限字段；`modules/admin/AdminGate.tsx:31-65` 是唯一拦截点。
- **影响**：新用户第一眼看到 13 个入口，其中「管理」是死按钮，加大「这系统是给谁用的」困惑。
- **修复建议**：`NavItem` 增加可选 `requiresPlatformRole` / `requiresSpaceRole`，`Layout` 用 `useAuth().user.platform_role` 过滤（`AdminGate` 保留作二道防线）。

#### UX-P2-2 `nav.order` 撞号：练习(30)=目标与计划(30)、管理(90)=设置(90)，练习被排到第 5 位

- **现象**：排序结果 = 今日任务10 → 题库20 → AI导师25 → **目标与计划30 → 练习30** → 诊断33 → 测评35 → 知识库40 → 知识图谱42 → 报告45 → 项目50 → 管理90 → 设置90。撞号时按 `id` 字典序兜底（`planning` < `practice`）。首页主 CTA 是「开始练习」，但练习在导航里排第 5。
- **证据**：`modules/practice/index.ts:8`（order 30）、`modules/planning/index.ts:15`（order 30）、`modules/admin/index.ts:18`（90）、`modules/settings/index.ts:18`（90）；兜底排序 `registry.ts:298-303` 与 `:318`。
- **修复建议**：练习改 15 或把「目标与计划」调到 32；admin/settings 用 90/91 区分。

#### UX-P2-3 移动端底部导航塞了 13 项，只能横向滚动

- **证据**：`frontend/src/kernel/ui/Layout.tsx:150-156`（底部 `Nav` 用同一份 `navItems`）；`frontend/src/index.css:1113-1136`（`.nav--bottom { overflow-x:auto }`，`.nav-link { flex:1 0 auto; min-width:64px }`）。13×64px ≈ 832px，手机上必然要横滑才能看到「设置」。
- **影响**：移动端主导航可用性差；且底部栏与抽屉菜单重复。
- **修复建议**：底部栏只放 4–5 个高频项（今日任务/练习/题库/报告），其余进「更多」抽屉。

#### UX-P2-4 429 没有专门表现，也不读 `Retry-After`

- **现象**：后端已按标准返回 `Retry-After` 头 + `details.retry_after`（秒），前端只把它当普通错误：`displayMessage` = `消息（code）`，所以用户看到的是「尝试次数过多，请稍后再试（too_many_attempts）」，**不知道要等多少秒**，按钮也不禁用/不倒计时，容易越点越锁。
- **证据**：`frontend/src/kernel/api/client.ts:139-144`（`displayMessage` 不含 429 分支）；全前端 `grep '429'` 只命中 `client.ts:261`（refresh 时把 429 当暂时性故障）与 `kernel/offline/queue.ts:141`（队列重试策略），**没有一处读 `retry_after`**；后端确实给了：`backend/app/kernel/errors.py:53-78`、`kernel/http/errors.py:60-63`。
- **修复建议**：`ApiError` 增 `retryAfterSeconds`（从 `details.retry_after` / `Retry-After` 头读），登录页收到 429 时禁用提交并显示倒计时。

#### UX-P2-5 空态文案让你「去题库导入」，但没有链接

- **证据**：`modules/practice/PracticePage.tsx:267-273`（「先去题库导入题目」无 action）；`modules/tutor/TutorHomePage.tsx:184-190`（「可以先用后端导入接口灌一批题」——直接把后端接口名写给终端用户，且「自由提问」在右侧没有锚点/链接）。对照做对的：`DashboardPage.tsx:142-147`、`:210-215` 带 `<Link>`。
- **修复建议**：两处都给 `<Link to="/questions/import">去导入题目</Link>`；导师页文案改成用户语言。

#### UX-P2-6 `expected_duration_ms` 的 422 兼容层已是死代码，注释还在说「后端还不接受」

- **现象**：`submitAttemptCompat()` 会在字段级 422 时剥掉 `expected_duration_ms` 重放一次；但仓库与线上后端的 `AttemptCreate` **早已接受**该字段，这段回退永远不会命中，注释却会误导后来人以为契约没补齐。
- **证据**：`frontend/src/modules/practice/offline.ts:30-52` 与 `modules/practice/PracticePage.tsx:449-452` 的注释；`backend/app/modules/attempts/schemas.py:77-85`（字段已存在）；线上 `/opt/personal-ai-learning/backend/app/modules/attempts/schemas.py`（2026-12-05 12:55）同样含该字段。
- **修复建议**：删掉 shim 与相应注释（或改成「历史兼容，可删」），并把 `expected_duration_ms` 补进 `kernel/api/types.ts` 的 `AttemptCreatePayload`。

#### UX-P2-7 `GET /ingestion/documents` 没有 `total`，`count=len(items)`，超过 50 份后列表静默截断

- **现象**：知识库页显示「最近 **N** 份文档」，这个 N 来自后端 `count`，而 `count` 是**本页返回条数**（被 `limit` 夹住），不是总数；也没有分页控件。文档一多，用户看到的永远是「最近 50 份」且无法翻页。
- **证据**：`backend/app/modules/ingestion/api.py:276-292`（`count=len(records)`，无 `total`）；`frontend/src/modules/library/api.ts:53-57`（`DocumentListResponse {items,count}`）；`modules/library/LibraryPage.tsx:373`、`:376`。
- **修复建议**：后端返回 `total`（`pipeline.list_documents` 加一次 `count(*)`），前端加「加载更多」或分页。

#### UX-P2-8 诊断/导师没有「会话列表」接口，只有「本机记住最近一次」

- **类型**：设计如此（但缺跨设备说明）
- **现象**：后端只有 `GET /diagnosis/sessions/{id}`、`GET /tutor/sessions/{id}`，`GET /diagnosis/sessions`、`GET /tutor/sessions` 实测 **405**；前端用 `localStorage` 记住「最近一次」，换设备/清缓存就找不回来，只能手贴 UUID（两个页面都已做 UUID 校验与错误文案，属于有意兜底）。
- **证据**：§⑤ 的 405 响应；`modules/diagnosis/storage.ts:1-8`（注释明写「后端没有列出的路由」）；`modules/tutor/TutorHomePage.tsx:26`、`:40-58`；`DiagnosisPage.tsx:173-227`。
- **修复建议**：后端补 `GET /{module}/sessions?limit&offset`（表结构都有），前端把「继续上次诊断」升级成「我的诊断历史」；短期至少在文案里加一句「仅本机记住」。

#### UX-P2-9 线上部署落后于仓库：`GET /platform/config/stage_tag` 线上 500，仓库版本已改成 `Any`

- **现象**：线上请求返回 500 `internal_error`；journal 里是 pydantic 校验错误「`value` Input should be a valid dictionary, input_value='college'」。**仓库当前版本已经能处理标量**（`value: Any = None`，并留了注释解释这个 500）；但线上跑的还是 `dict[str, Any]` 的旧版 → 说明部署落后于仓库（该修复文件 mtime 23:37:53，恰在审计期间，**可能是同批次修复刚落地**，不是历史遗留）。
- **证据**：
  - 线上：`GET /api/v1/platform/config/stage_tag → 500`；`GET /api/v1/platform/config/stage_profiles → 200`（§⑤）。
  - 线上代码：`/opt/personal-ai-learning/backend/app/modules/platform/schemas.py:19-22` = `value: dict[str, Any]`（mtime 15:16）。
  - 仓库代码（读于 23:38 左右）：`backend/app/modules/platform/schemas.py:12-30` = `value: Any = None`。
  - 服务端 traceback（journalctl `personal-ai-backend`，2026-12-05 23:38:36）：`platform/api.py:344` → `ConfigSectionResponse` 校验失败，`input_value='college'`。
- **影响**：前端 `settings` 页目前只操作 5 个段（`tutor/aqse/capacity/parse_routing/external_egress`，见 `modules/settings/policyApi.ts:31-37`），**不影响用户**；但它是「线上 ≠ 仓库」的确证，意味着其他已修问题也可能没上线。
- **修复建议**：重新部署 backend（`systemctl restart personal-ai-backend` 前先同步 `app/`），并把「仓库 HEAD 与部署目录一致性」加进发布检查（`docs/RELEASE_CHECKLIST.md`）。

#### UX-P2-10 登录成功后若自动切空间失败，界面报「登录失败」但令牌已写入（疑似）

- **类型**：疑似（需在「有 space 但切换失败」的条件下复现，本次未构造）
- **链路**：`login()` 先 `setTokens()`，再 `syncFromServer(true)`；后者在 `me.current_space_id === null` 时自动 `switchSpace(spaces[0])`。若 `switchSpace` 抛错（例如成员资格刚被撤销 → 403 `not_a_member`），`login()` 整体 reject → 登录页显示「登录失败」，但 `localStorage` 里已经写好有效令牌，`AuthProvider.status` 仍是 `anonymous` → **刷新页面反而登录成功**。
- **证据**：`frontend/src/kernel/auth/AuthProvider.tsx:171-178`（login 无 try/rollback）、`:86-93`（自动切空间）、`:134-148`（只有 restore 路径会 `clearSession`）；`modules/auth/LoginPage.tsx:51-60`。
- **修复建议**：`login()` 里把「取 token」与「首屏同步」拆开，同步失败时保留已登录态并 toast「已登录，但空间切换失败，请手动选择空间」，或失败时 `clearSession()` 回滚。

---

## ④ 契约不一致清单（前端调用 vs 后端 pydantic）

抽查方式：每个页面域至少 1 个请求，路径/方法/字段名逐项比对 `backend/app/modules/*/schemas.py`，并尽量在线上用 GET 实证（§⑤）。

| 模块 | 前端调用（文件:行） | 后端契约 | 结论 |
|---|---|---|---|
| dashboard | `GET /planning/tasks/today`、`GET /attempts/states/knowledge`、`GET /planning/capacity/today`（`modules/dashboard/api.ts:7,12,30`） | `planning/api.py:254`、`attempts/api.py:268`、`planning/api.py:400` | ✅ 通（线上 200，`tasks/today → []`、`states → {items,empty}`） |
| questions | `GET /questions/`（**带尾斜杠**）`limit/offset/scope/stage_tag/quality_grade/q`（`modules/questions/api.ts:19-29`） | `questions/api.py:270-303` | ✅ 通（`{"items":[],"total":0,"limit":3,"offset":0}`） |
| questions/import | `POST /questions/import` `{items, idempotency_key}`（`api.ts:119-126`） | `api.py:307-332`（`ImportRequest\|list\|单条`，`ImportItemIn` 继承 `QuestionCreateIn`，`extra="forbid"`） | ✅ 通（未执行写操作；`stage_tag` 可空，后端 `service.py:1202` 回退当前 space 学段，不会 422） |
| practice | `GET /questions/`、`POST /attempts`、`GET /attempts/states/knowledge?knowledge_point_ids=`（`modules/practice/api.ts:19-54`） | `attempts/schemas.py:62-98`（`extra="forbid"`，字段齐全，含 `expected_duration_ms`/`error_type`） | ✅ 通（payload 字段与 schema 逐项对上） |
| practice（选项渲染） | 只用 `options` 的 key（`PracticePage.tsx:426-440`） | `options: list[Any] \| dict[str,Any] \| None`（`questions/schemas.py:28`），三种形态都可能 | ⚠️ **半通**：契约允许的三种形态里，只有 dict/对象形态能「凭 key 直接填」；数组形态必须靠 `normalizeOptions` 才能显示文本 → UX-P1-1 |
| practice（答案判分） | 猜 `value/values/answer/correct`，兜底 `text`（`modules/practice/judge.ts:17-18,48-59`） | `answer: dict[str, Any]`（`questions/schemas.py:71`），键名由题型/导入方式决定 | ⚠️ **半通但安全**：命中就给自动判分，命中不了就降级为「自评」，不会误判成对/错 → 标「设计如此」，不计 bug。**唯一真实风险是选项文本缺失（UX-P1-1）让用户无从选择** |
| tutor | `GET /questions/`、`POST /tutor/sessions`、`.../turn`、`.../hint/accept`、`.../hint/decline`、`.../pause`、`.../solution`、`.../progress`、`.../rubric`（`modules/tutor/api.ts`） | `tutor/api.py:320-446` | ✅ 路径/字段一致（写操作未执行） |
| diagnosis | `POST /diagnosis/sessions`（body `{stage_tag}`）、`GET /…/{id}`、`.../next-question`、`.../answer`、`.../stop`、`.../verdict`（`modules/diagnosis/api.ts:111-145`） | `diagnosis/api.py:152-209` | ✅ 通；`GET /diagnosis/sessions` 前端**不调用**，线上 405（无列表路由，见 UX-P2-8） |
| assessment | `GET /assessment`（**无尾斜杠**）、`POST /assessment`、`.../start`、`.../answer`、`.../submit?force=`、`.../report`（`modules/assessment/api.ts:152-216`） | `assessment/api.py:73-114` 同时注册 `""` 与 `"/"` | ✅ 通（线上无 307/零重定向，`{"items":[],"total":0,"limit":50,"offset":0}`） |
| library | `GET /ingestion/documents?limit&offset`、`POST /documents`（`content_base64`）、`POST /documents/{id}/parse`、`GET /parse-tasks`、`POST /retrieval/search`（`modules/library/api.ts:130-211`） | `ingestion/api.py:251-341,397-427` | ⚠️ 列表契约缺 `total`、`count=len(items)`（UX-P2-7）；其余一致 |
| graph | `GET /knowledge/graph/tree?stage_tag&subject&max_depth`、`/graph/search?q`、`/nodes/{id}`、`/nodes/{id}/prerequisites`、`/nodes/{id}/children`、`/graph/stats`（`modules/graph/api.ts:114-164`） | `knowledge/api.py:193-247,333-380` | ✅ 通（线上 200；`children → {items:[],total:0}`） |
| report | `GET /platform/growth/overview?period`、`/growth/report?period`、`/growth/snapshots?limit`（`modules/report/api.ts:72-83`） | `platform/api.py:878-916`（`period: GrowthPeriod`）、`:791-812` | ✅ 通（线上 200） |
| projects | `GET /projects?status&project_type&limit&offset`（`modules/projects/api.ts:46-56`） | `projects/api.py:141-163`（`alias="status"`） | ✅ 通 | 
| admin | `GET /identity/spaces`、`POST /identity/spaces`、`GET /spaces/{id}/members?status`、`POST /spaces/{id}/invite`、`DELETE …/members/{uid}`、`GET /questions/contributions?status&limit`、`GET /platform/confirmations?status&limit`、`POST /platform/confirmations/{id}/accept`、`POST /platform/confirmations/{id}/reject` | `identity/api.py:149-278`、`questions/api.py:336-352`、`platform/api.py:382-545` | ✅ 通（线上 200）；**缺** `admin/users/{id}/activate` 调用（UX-P0-1）、**缺** `invitations/accept`（UX-P1-2） |
| settings | `GET /tutor/llm/models?force`、`GET /tutor/llm/config`、`PUT /tutor/llm/config`、`GET /platform/config/{section}`、`PUT /platform/config/{section}`、`GET /config/versions`、`POST /config/rollback/{v}`（`modules/settings/api.ts:74-90`、`policyApi.ts:80-113`） | `tutor/api.py:569-695`、`platform/api.py:303-420` | ✅ 通（线上 `llm/models available:true`、`llm/config config_present:true`）；`config/stage_tag` 段线上 500 但前端不碰（UX-P2-9） |

**分页口径**：全前端只用 `limit/offset`，**没有** `page/page_size` 混用（`grep -n 'page_size\|page=' frontend/src` 命中 0）；后端一律 `limit/offset` → ✅ 一致。
**必填字段/字段名**：`stage_tag`、`question_id`、`space_id`、`refresh_token`、`content_base64` 全部一致；唯一「疑似不一致」是 `options`/`answer` 的**形态**（不是名字），见上表 practice 两行。

---

## ⑤ 线上只读验证记录（全部为 GET，除登录/切空间）

环境：`post@192.168.4.1`，后端 `127.0.0.1:8000`（`personal-ai-backend.service`），nginx `:8084`；会话通过 `POST /identity/auth/login` + `POST /identity/auth/switch-space` 建立（与前端登录后的自动行为一致，**会写一条 refresh token 轮换记录**，未执行任何业务写操作，未打印口令）。

```text
login -> 200 ; /auth/me -> platform_role=admin, is_active=true, current_space_id=null
              spaces: 默认空间 | stage_tag=college | kind=individual | role=owner
GET /identity/admin/users?limit=50 -> 200  [{"email":"admin@local.lan", ...}]   # 全平台仅 1 个账号
GET /identity/spaces               -> 200  1 条（见上）
GET /questions/?limit=3&offset=0    -> 200  {"items":[],"total":0,"limit":3,"offset":0}
GET /questions/wrongbook/stats      -> 200  collected=0 collected_total=0 sold=0
GET /questions/contributions?status=pending -> 200 {"items":[],"total":0}
GET /questions/my/set               -> 200  {"items":[],"total":0}
GET /attempts?limit=3               -> 200  {"items":[],"total":0,"limit":3,"offset":0}
GET /planning/tasks/today           -> 200  []
GET /planning/goals|plans|tasks|due -> 200  [] (4 个接口全空)
GET /planning/capacity/today        -> 200  total=0 quota=16 remaining=16
GET /planning/load/status           -> 200  rate=null consecutive_low_days=0
GET /assessment/                    -> 200  {"items":[],"total":0,"limit":50,"offset":0}
GET /ingestion/documents?limit=3    -> 200  {"items":[],"count":0}          # 无 total
GET /ingestion/parse-tasks?limit=3  -> 200  {"items":[],"count":0}
GET /projects?limit=3               -> 200  {"items":[],"total":0,...}
GET /platform/confirmations?status=pending -> 200 []
GET /platform/growth/overview       -> 200  evidence.total=0, tasks.planned=0, streak_days=0
GET /platform/growth/report         -> 200  ... suggestions["本周期没有作答记录..."]
GET /platform/growth/snapshots?limit=2 -> 200 1 条周快照（空数据）
GET /knowledge/graph/stats          -> 200  nodes=10 edges=10 by_stage={"middle":10}
GET /knowledge/graph/tree?stage_tag=college&max_depth=2 -> 200 total=0 returned=0 roots=[]
GET /knowledge/nodes?limit=3        -> 200  3 条，全部 stage_tag=middle（样例：有理数 / 整式）
GET /knowledge/capabilities         -> 200  5 条
GET /knowledge/nodes/{id}/children  -> 200  {"items":[],"total":0}
GET /knowledge/nodes/{id}/prerequisites?max_depth=2 -> 200 prerequisite_ids=[]
GET /tutor/llm/config               -> 200  config_present=true has_api_key=true available_models=[deepseek-*]
GET /tutor/llm/models               -> 200  available=true, models=1
GET /ingestion/parse/config         -> 200  stage_tag=college parse_profile=academic_latex
                                            page_type_overrides.photo.primary=general_vl
GET /diagnosis/sessions             -> 405  {"error":{"code":"http_405",...}}   # 无列表路由
GET /tutor/sessions                 -> 405  {"error":{"code":"http_405",...}}   # 无列表路由
GET /platform/config/stage_tag      -> 500  {"error":{"code":"internal_error","message":"服务内部错误"}}
GET /platform/config/stage_profiles -> 200  {"section":"stage_profiles", ... "value":{middle/...}}
```

**SPA 路由实测（证明 200 不等于「有页面」）**：

```text
/login /register /logout /dashboard /questions /questions/import /questions/wrongbook
/tutor /planning /planning/goals /planning/plans /planning/tasks /practice /diagnosis
/assessment /library /library/search /graph /report /projects /admin /admin/review
/admin/spaces /settings /nope
  -> 全部 HTTP 200 text/html 1256 bytes，body 都含 <div id="root">（nginx try_files 回退）
     —— 共 26 条路径（25 条真实路由 + /nope 反例）
```

结论：**`curl` 200 完全不能证明路由可用**（`/nope` 也是 200）。所以「死链接/空白页」改由代码判定：

- 13 个业务模块的 `routes.tsx` 逐条核对，**每个路由都绑定了真实组件**，无 `return null` / `TODO` / 「未实现」占位页。全仓 `grep 'TODO|未实现|暂未|敬请期待|not implemented|占位'` 只有 6 命中：`_template/api.ts:21` 的 1 处 `TODO`（脚手架，`_template` 被 `registry.ts:247` 的负向 glob 排除，不进 bundle）、2 处「后端暂未提供」的**说明性注释**（`graph/EdgeWeightEditor.tsx:110` 说没有「列出边」接口、`tutor/TutorHomePage.tsx:26` 说没有会话列表接口，与实测 405 一致）、2 处 UI 骨架注释（`EmptyState.tsx:7`、`Loading.tsx:13`）、1 处脚手架占位符说明。
- 未匹配路径落到 `kernel/ui/NotFoundPage.tsx`（有「页面不存在 + 回到首页」）。
- 构建产物核对：`/opt/personal-ai-learning/frontend/dist/assets/index-CaI1XORl.js` 内含 **14 个** `modules/*/index.ts` 键（13 业务 + auth），确认线上跑的是 13 模块版本，不是历史 5 模块版本。

---

## ⑥ 未验证项与原因

| # | 未验证 | 原因 | 影响 |
|---|---|---|---|
| 1 | 所有 **写** 端点（register / import / attempts / diagnosis sessions / assessment create / tutor sessions / create-space / invite / activate）的真实线上行为 | 任务要求「禁止改数据、禁止 DELETE/PUT」，POST 业务写会落库；因此只做静态契约比对 | 相关结论标为「静态可证」；未把「接口一定成功」写成已实测 |
| 2 | 429 的真实页面表现（倒计时/锁定） | 需要连续失败登录触发锁定，会把**唯一的管理员账号/IP** 锁住，代价过高 | UX-P2-4 只做静态判定（前端零处读 `retry_after`） |
| 3 | 非管理员账号的真实 UI（导航、403 页、设置页 403） | 线上只有 1 个账号，创建第二个账号属于写操作 | 只能静态读 `AdminGate` / `SettingsPage.tsx:185-236` / `AdminSpacesPage.tsx:117` 判断 |
| 4 | 图片是否真的「无可用解析通道」（provider_disabled） | 需要 `POST /documents/{id}/parse`（写操作）；只确认了「上传不发起解析」这一事实与本地通道只吃文本的代码注释 | UX-P1-3 的「永不产出」按「不发起解析」定为确认；「即使发起也失败」标为强推断 |
| 5 | 移动端真机渲染（底栏横滚、抽屉、表格溢出） | 无真机/浏览器自动化；只读 CSS（`index.css:1081-1146`） | UX-P2-3 为静态推断，建议真机复核 |
| 6 | 仓库 HEAD 与线上部署的**完整**差异 | 部署目录无 `.git`；只逐字比对了 `platform/schemas.py`（已证漂移）与 `attempts/schemas.py`（一致） | UX-P2-9 只报了已证的一处；建议发布流程加全量 diff |
| 7 | 审计中途 SSH 两次超时（约 23:37 与 23:41，各 ~40s） | 树莓派链路抖动；重试后恢复，最后一次批量 GET 完整跑完 | 不影响已记录证据；HTTP(8084) 期间一直 200 |

---

## ⑦ 给修复排期的建议顺序

1. **UX-P0-1 + UX-P0-2**（一天量级，纯前端 + 一个已有接口）：admin 加「用户激活」页；`SpaceRequired` 加「创建空间」并放行 admin 模块的 spaces 页。这两条一修，「新用户能不能进来」才算通。
2. **UX-P1-1**（半天）：练习页改用 `normalizeOptions` —— 这是唯一一处「功能声称能做但实际做不了」的渲染缺陷。
3. **UX-P1-3 / UX-P1-2**（各半天）：拍照上传后立刻 `submitParse` + 轮询；加 `/invitations/accept` 公共路由。
4. **UX-P1-4**（后端半小时）：`POST /identity/auth/logout` + 前端尽力调用。
5. **UX-P1-5 / UX-P2-5**（文案+横幅）：让「空」变成「可理解的空」。
6. 其余 P2 按发布节奏带走；`UX-P2-9` 建议尽快重新部署 backend，避免「仓库已修但线上仍坏」继续扩散。