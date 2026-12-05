# 前端模块指南（MODULE_GUIDE_FRONTEND）

> 目标：**加功能 = 新建一个文件夹**。不改路由表、不改导航、不改 `App.tsx`。
> 新增 `src/modules/<id>/index.ts` 后，路由自动挂载、导航自动出现、鉴权与 space 守卫自动生效。

- 技术栈：Vite 6 + React 18 + TypeScript strict + react-router-dom 6 + 原生 fetch + 纯 CSS
- PWA：手写 `public/manifest.webmanifest` + `public/sw.js`（不依赖 `vite-plugin-pwa`）
- 工作目录：本文件所有路径都相对 `frontend/`

---

## 0. 30 秒版

```bash
cd frontend
pnpm new:module wrongbook --title "错题本" --order 40
# 改 src/modules/wrongbook/api.ts  → 真实接口
# 改 src/modules/wrongbook/WrongbookPage.tsx → 页面
pnpm typecheck && pnpm build
```

`App.tsx`、`kernel/modules/registry.ts`、导航代码**一行都不用动**。

---

## 1. 目录结构

```
frontend/
├── index.html                     # 引用 manifest.webmanifest
├── vite.config.ts                 # /api → http://127.0.0.1:8000 代理
├── tsconfig.json / tsconfig.node.json
├── pnpm-workspace.yaml            # pnpm 11 的 allowBuilds（放行 esbuild）
├── .env.example                   # VITE_API_BASE_URL / VITE_ENABLE_DEV_LOGIN
├── public/
│   ├── manifest.webmanifest       # PWA manifest（可安装）
│   ├── sw.js                      # 手写 Service Worker（缓存策略见文件头）
│   └── icons/                     # icon.svg + 192/512/maskable PNG（scripts/generate-icons.mjs 生成）
├── scripts/
│   ├── new-module.mjs             # pnpm new:module
│   └── generate-icons.mjs         # pnpm icons（无依赖手写 PNG 编码）
└── src/
    ├── main.tsx                   # 挂载 + 生产环境注册 SW
    ├── App.tsx                    # 由 registry 生成路由（不含任何模块名）
    ├── index.css                  # 设计令牌 + 布局 + 通用组件样式
    ├── kernel/
    │   ├── api/
    │   │   ├── client.ts          # fetch 封装：baseURL、Bearer、401 刷新一次、skipAuthRefresh、错误信封
    │   │   ├── types.ts           # 后端 DTO 的 TS 投影
    │   │   ├── session.ts         # localStorage 会话 + 401 广播（不依赖 React）
    │   │   ├── identity.ts        # 登录/注册/me/switch-space（refresh 在 client 内部）
    │   │   └── knowledge.ts       # 知识点只读接口
    │   ├── auth/
    │   │   ├── authContext.ts     # 类型 + createContext
    │   │   ├── AuthProvider.tsx   # 状态机：恢复/登录/登出/切 space/开发者登录
    │   │   └── useAuth.ts
    │   ├── modules/
    │   │   ├── types.ts           # FrontendModule 契约（唯一需要读的接口文件）
    │   │   ├── registry.ts        # import.meta.glob 自动发现 + 校验 + 排序
    │   │   └── ModuleOutlet.tsx   # 鉴权 / space 守卫 / 错误边界 / <Outlet/>
    │   ├── hooks/
    │   │   ├── useAsyncData.ts    # loading/error/data/reload 四件套
    │   │   └── useKnowledgeNames.ts
    │   └── ui/
    │       ├── Layout.tsx         # 桌面侧边栏 + 移动端抽屉/底部导航
    │       ├── Nav.tsx            # 导航由 registry.navItems 生成
    │       ├── Toast.tsx          # useToast()
    │       ├── Loading.tsx        # LoadingBlock / Spinner
    │       ├── EmptyState.tsx
    │       ├── ErrorState.tsx
    │       ├── ErrorBoundary.tsx  # 模块级 + 应用级；展示模块清单错误
    │       ├── SpaceRequired.tsx  # 「已登录但没有 space」
    │       ├── MasteryBadge.tsx   # 五级状态徽标 + 掌握度进度条 + 等级差
    │       └── NotFoundPage.tsx
    └── modules/
        ├── _template/             # 模板（下划线开头 → 不被发现、不进 bundle）
        ├── auth/                  # 公共模块：/login /register /logout（不套 Layout）
        ├── dashboard/             # /dashboard
        ├── questions/             # /questions、/questions/:questionId
        └── practice/              # /practice?questionId=...
```

模块内部约定（推荐，不强制）：

```
src/modules/<id>/
├── index.ts        # manifest：默认导出 FrontendModule（不要写 JSX —— 见 §8.2）
├── routes.tsx      # 路由数组（JSX 放这里）
├── api.ts          # 本模块的接口调用
├── *Page.tsx       # 页面
└── <id>.css        # 模块样式（可选）
```

---

## 2. 模块契约

```ts
// src/kernel/modules/types.ts
export interface FrontendModule {
  id: string;                 // 必须等于目录名
  title: string;
  description?: string;
  nav?: { label: string; icon?: string; order: number; hidden?: boolean };
  routes: RouteObject[];      // react-router **相对**路由
  requiresAuth?: boolean;     // 默认 true
  requiresSpace?: boolean;    // 默认 true
}
```

| 字段 | 规则 |
|---|---|
| `id` | 必须等于目录名，且匹配 `^[a-z][a-z0-9_]*$`；不一致 → 开发模式直接报错 |
| `title` | 非空字符串，用于页面标题与错误边界文案 |
| `nav` | 省略 = 不进导航（但路由仍生效）；`order` 升序，相同按 id 字典序 |
| `nav.icon` | 内置图标 key：`dashboard` / `book` / `practice` / `chart` / `grid` / `spark`，未知 key 用默认图标 |
| `nav.hidden` | 保留路由但不出现在导航里（例如设置页） |
| `routes` | 非空数组；`path` 必须是相对路径（不能以 `/` 开头、不能含 `?` `#`）；根页面用 `{ index: true }` |
| `requiresAuth: false` | **公共模块**：路由挂到**根路径**（`/login` 而不是 `/auth/login`），不套 Layout |
| `requiresSpace: false` | 不要求 space 上下文（登录页、个人设置等） |

挂载规则（registry 计算，不需要你写）：

| 模块 | 实际路由 |
|---|---|
| `dashboard`（默认） | `/dashboard`、`/dashboard/<子路径>` |
| `questions`（默认） | `/questions`、`/questions/:questionId` |
| `auth`（`requiresAuth:false`） | `/login`、`/register`、`/logout` |
| 首页 `/` | 自动指向**第一个带导航的模块**；没有模块时退到公共路由 |

---

## 3. registry 是怎么工作的

`src/kernel/modules/registry.ts` 在**构建期**静态发现所有模块：

```ts
const found = import.meta.glob<ModuleNamespace>(
  ['../../modules/*/index.ts', '!../../modules/_*/index.ts'],
  { eager: true },
);
```

> ⚠️ 两个必须知道的细节（与最初需求文字不同，已实测修正）：
> 1. **相对路径是 `../../modules/`**：`registry.ts` 位于 `src/kernel/modules/`，
>    `../modules/*` 会解析成 `src/kernel/modules/*` 自身 → 一个模块都发现不了（导航静默为空）。
> 2. glob 参数**必须是字面量**：抽成常量会报 `Invalid glob import syntax: Could only use literals`。
>
> 数组形式里的 `!` 是负向匹配，用来排除 `_` 前缀目录：`_template` 只做脚手架，**不会被打进 bundle**
> （已验证：产物中不含模板文案）。

校验（`toModule` + 跨模块去重）：

1. `id` 与目录名一致、命名合法；
2. `title` 非空、`routes` 非空且每条路由是合法的相对路径；
3. 挂载后的**绝对路径全局唯一**（跨模块也算）——两个模块都想占 `/practice` 会报冲突；
4. `nav.order` 是有限数字。

失败时的行为：

- **开发模式**：`registry.fatalIssues` 非空 → `App.tsx` 的 `ManifestGuard` 在渲染期抛出
  `ModuleRegistryError`，外层 `ErrorBoundary` 展示「哪个文件、哪条规则」；
- **生产构建**：坏模块被跳过、`console.error` 记录，其余模块照常工作（不因一个模块白屏）。

路由组装（`App.tsx`，与具体模块无关）：

```tsx
{ element: <RootProviders />, children: [
    { index: true, element: <HomeRedirect /> },
    { element: <AppLayout />, children: [
        ...registry.modules.filter(m => m.requiresAuth !== false).map(m => ({
          path: m.id, element: <ModuleOutlet module={m} />, children: m.routes,
        })),
        { path: '*', element: <NotFoundPage /> },
      ] },
    ...registry.modules.filter(m => m.requiresAuth === false).flatMap(m => m.routes),
  ] }
```

`ModuleOutlet` 一次性给所有私有模块加上：

- 登录守卫（未登录 → `/login?next=<当前路径>`）；
- space 守卫（没有 `space_id` → 「请选择学习空间」而不是一堆 401）；
- 模块级 `ErrorBoundary`（一个模块崩了不影响别的模块）；
- `<Outlet/>`。

---

## 4. 5 分钟加一个模块

### 4.1 生成

```bash
cd frontend
pnpm new:module wrongbook --title "错题本" --order 40
```

实际输出（已实测）：

```
✔ 已创建模块 wrongbook（错题本，nav.order=40）
  · src/modules/wrongbook/WrongbookPage.tsx
  · src/modules/wrongbook/api.ts
  · src/modules/wrongbook/index.ts
  · src/modules/wrongbook/routes.tsx
  · src/modules/wrongbook/wrongbook.css
```

脚本规则：`name` 必须匹配 `^[a-z][a-z0-9_]{1,30}$`；目标目录已存在、名字与已有模块/保留名冲突、
参数非法都直接失败（不会覆盖任何文件）。`--order` 同时改写 `index.ts` 里的 `nav.order`。

### 4.2 改 manifest（`index.ts`）

```ts
import type { FrontendModule } from '../../kernel/modules/types';
import { routes } from './routes';

const wrongbookModule: FrontendModule = {
  id: 'wrongbook',
  title: '错题本',
  description: '按知识点聚合的高频错题。',
  nav: { label: '错题本', icon: 'book', order: 40 },
  routes,
  requiresAuth: true,
  requiresSpace: true,
};

export default wrongbookModule;
```

### 4.3 改 API（`api.ts`）

```ts
import { api } from '../../kernel/api/client';

export interface WrongBookItem {
  item_id: string;
  question_id: string;
  kind: string;
  note: string | null;
  created_at: string;
  updated_at: string;
}

/** GET /api/v1/questions/my/set?kind=wrong */
export function listWrongBook(): Promise<{ items: WrongBookItem[]; total: number }> {
  return api.get<{ items: WrongBookItem[]; total: number }>('/questions/my/set', {
    query: { kind: 'wrong' },
  });
}
```

> `api.get<T>` 的 `T` 必须显式写：它无法从参数推断（否则就是 `unknown`，赋给具体类型会报错）。

### 4.4 改页面（`WrongbookPage.tsx`）

```tsx
import type { ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { listWrongBook } from './api';
import './wrongbook.css';

export default function WrongbookPage(): ReactElement {
  const book = useAsyncData(listWrongBook, []);
  const items = book.data?.items ?? [];

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">错题本</h1>
          <p className="page__subtitle">销号规则由后端判定：需要一次无提示延迟复测或变式通过。</p>
        </div>
      </header>

      <section className="card">
        {book.loading ? <LoadingBlock label="加载错题…" /> : null}
        {!book.loading && book.error ? (
          <ErrorState error={book.error} onRetry={book.reload} />
        ) : null}
        {!book.loading && !book.error && items.length === 0 ? (
          <EmptyState glyph="📕" title="错题本是空的" description="答错一道题后就会出现在这里。" />
        ) : null}
        {items.length > 0 ? (
          <ul className="wrongbook-list">
            {items.map((item) => (
              <li key={item.item_id} className="wrongbook-item">
                <span>{item.note ?? item.question_id}</span>
                <Link to={`/questions/${item.question_id}`} className="btn btn--ghost btn--sm">
                  查看
                </Link>
              </li>
            ))}
          </ul>
        ) : null}
      </section>
    </div>
  );
}
```

### 4.5 验证

```bash
pnpm typecheck   # strict + noUncheckedIndexedAccess
pnpm build       # 产物应包含新模块
```

导航项会自动出现在侧边栏/底部导航，路径 `http://<host>/wrongbook`。
本地开发用 `pnpm dev`（Vite 的 eager glob 会感知新增文件；偶尔需要重启 dev server）。

---

## 5. 内核常用件

| 你需要 | 用这个 |
|---|---|
| 调接口 | `import { api } from '../../kernel/api/client'` → `api.get/post`；PUT/DELETE 用 `request()` |
| 错误提示 | `import { ApiError } from '.../client'`；`error.displayMessage` 已含 `code` 与 422 字段明细 |
| 列表加载 | `useAsyncData(loader, deps)` → `{ data, loading, error, reload }` |
| 三件套 | `LoadingBlock` / `EmptyState` / `ErrorState` |
| Toast | `const toast = useToast(); toast.success('已保存')` |
| 登录态 | `const { user, currentSpaceId, role } = useAuth()` |
| 五级状态 | `MasteryBadge`（徽标）/ `MasteryBar`（概率条）/ `masteryDelta`（升降级） |
| 知识点名 | `useKnowledgeNames()` + `knowledgeLabel(names, id)` |

`client.ts` 已经处理：`VITE_API_BASE_URL`（默认 `/api/v1`）、Bearer、业务请求 401 刷新一次、
刷新失败（后端拒绝）才清会话并广播跳登录、超时（20s）、后端错误信封 `{error:{code,message,details,request_id}}`。
登录 / 注册这类「会话建立端点」用 `skipAuthRefresh: true` 标记：401 是业务错误（如 `invalid_credentials`），
不刷新、不清会话、不跳登录；断网 / 5xx 导致的刷新失败也保留会话，只提示重试。
**不要**在模块里直接 `fetch`。

---

## 6. 与后端契约的对应（已实现部分）

| 页面 | 前端调用 | 后端 |
|---|---|---|
| 登录 | `POST /identity/auth/login` | 返回 access(15min)+refresh(7d) |
| 注册 | `POST /identity/auth/register` | 201，`is_active=false`，需管理员激活 |
| 恢复身份 | `GET /identity/auth/me` | 用户 + 可见空间 + 当前 space |
| 切换空间 | `POST /identity/auth/switch-space` | 重签含 `space_id` 的 token |
| 刷新 | `POST /identity/auth/refresh` | client 内部自动调用 |
| 今日任务 | `GET /planning/tasks/today` | `TaskOut[]` |
| 容量配额 | `GET /planning/capacity/today` | `CapacityOut`（失败不影响任务列表） |
| 掌握状态 | `GET /attempts/states/knowledge` | `{items, empty}` |
| 题库列表 | `GET /questions/?limit=20&offset=` | `QuestionListOut`（带尾斜杠，否则 307） |
| 题目详情 | `GET /questions/{id}` | `QuestionOut` |
| 提交作答 | `POST /attempts` | `AttemptEventResponse`（含 `evidence_weight`） |
| 单点状态 | `GET /attempts/states/knowledge?knowledge_point_ids=a,b` | 用于展示五级状态变化 |
| 知识点 | `GET /knowledge/nodes?limit=200` | `KnowledgeNodeListResponse` |

**没有 space 就没有业务接口**：后端每个请求只认 token 里的 `space_id`。登录后 `AuthProvider`
若发现 `current_space_id` 为空但账号有空间，会自动 `switch-space` 一次。

开发联调（后端 JWT 流程未跑通时）：登录页 →「开发者登录」→ 填 `X-User-Id` / `X-Space-Id` / `X-Role`
（模板页可直接「生成一对 UUID」）。这要求后端 `dev_auth_enabled=true`（默认开），
且 UUID 在数据库里真实存在（用户 + 成员关系），否则业务接口会 403/404。

---

## 7. 作答的证据口径（前端必须遵守的硬规则）

后端会拒绝（422）以下组合，前端已自动纠正，新增作答类页面时请沿用：

| 规则 | 前端表现 |
|---|---|
| `hint_level_used ∈ {L2,L3,L4}` → `evidence_type` 必须 `E3` | 选 L2 以上自动锁 E3 并禁用下拉 |
| `viewed_solution_before_answer=true` → 不得 `E1/E4/E5` | 勾选后这三个选项禁用，自动降级 E3 |
| 只有 `E1/E4/E5` 计入独立掌握 | 结果卡片显式标注「计入独立掌握：是/否」 |
| `evidence_weight` 由后端按六档表填充 | 前端只展示返回值，**不在前端算权重** |
| `E6` 只有 `step_records.objective` / `auto_graded` 为 `true` 才按客观 0.85，否则按主观 0.60 | 作答页不发送 `step_records`，因此 E6 文案只标 0.60（不展示 0.85） |
| `client_attempt_id` 保证幂等 | 每次提交用 `crypto.randomUUID()`；命中幂等时提示「原事件」 |

另外注意项目书 4.6：界面**不要**直接展示「不确定性 0.73」这类区间数字给用户，
用五级状态 + 概率条即可（`uncertainty` 已在 DTO 里，但 dashboard/practice 默认不显示）。

---

## 8. 常见坑

1. **glob 路径与字面量**：见 §3 的两个 ⚠️。新增模块后导航没出现，先确认 `src/modules/<id>/index.ts` 存在
   且默认导出了对象。
2. **`index.ts` 里不要写 JSX**：文件名是 `.ts` 不是 `.tsx`（glob 只认 `index.ts`）。
   路由数组放 `routes.tsx`，`index.ts` 只 import。
3. **路由 `path` 必须相对**：`{ path: '/items' }` 会被 registry 报错；写 `'items'`。
4. **公共模块不要声明 `index` 路由**：`/` 由 `HomeRedirect` 统一决定，公共模块的 index 路由会被忽略。
5. **尾斜杠**：后端 `@router.get("/")` 的接口必须带 `/`（`/questions/`）；`@router.post("")` 的不带
   （`/attempts`）。带错会多一次 307。
6. **不要直连 fetch**：绕过 `client.ts` 会丢鉴权、错误信封和 401 自动刷新。自己调登录 / 注册类端点时
   记得传 `skipAuthRefresh: true`，否则密码错的 401 会被当成「会话过期」。
7. **`requiresSpace` 默认 true**：新模块如果只读公共数据（例如帮助页），显式写 `requiresSpace: false`。
8. **CSS 类名别撞车**：模块样式用模块前缀（`.wrongbook-*`），公用样式在 `src/index.css`。
9. **PWA 缓存**：`sw.js` 只缓存同源 GET、跳过 `/api/`；改了发布版本号 `CACHE_VERSION` 才会清旧缓存。
10. **开发者登录的 UUID**：随便生成的 UUID 只能过鉴权层，业务查询会因为「不是真实成员」而 403。

---

## 9. 新增模块验收清单

- [ ] `pnpm new:module <id>` 成功，生成 5 个文件
- [ ] `pnpm typecheck` 通过（strict，无 `any`）
- [ ] `pnpm build` 通过，产物含新模块文案
- [ ] 导航自动出现，`/<id>` 可打开
- [ ] 加载 / 错误 / 空态三件套齐全
- [ ] 未登录访问 `/<id>` 自动跳 `/login?next=...`
- [ ] 没有 space 时显示「请选择学习空间」而不是 401 页面
- [ ] 提交类按钮有防重复点击（`disabled={submitting}`）
- [ ] 移动端（<860px）底部导航可用、不遮挡内容
- [ ] 没有改 `App.tsx` / `registry.ts` / `Layout.tsx`

---

## 10. 设计取舍（为什么和最初需求文字略有不同）

| 差异 | 原因 |
|---|---|
| glob 用 `../../modules/*/index.ts` | `registry.ts` 在 `src/kernel/modules/`；`../modules` 会指向自身，实测一个模块都发现不了 |
| glob 用数组 + `!../../modules/_*/index.ts` | 排除模板，避免 `_template` 被打进生产 bundle（已用产物字符串验证） |
| 路由放 `routes.tsx` | glob 只匹配 `index.ts`（`.ts` 不能写 JSX）；manifest 保持纯数据更易校验 |
| `pnpm-workspace.yaml` 里 `allowBuilds: esbuild` | pnpm 11 不再读 `package.json` 的 `pnpm` 字段，默认忽略安装脚本；不放行 esbuild 会导致 `pnpm install` 非零退出 |
| 额外提供 `pnpm icons` | manifest 需要 192/512 PNG；用 Node 原生 zlib 手写 PNG，不引第三方依赖 |