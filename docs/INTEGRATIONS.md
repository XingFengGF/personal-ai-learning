# 集成总表（INTEGRATIONS）

> 本文汇总本轮落地的 **6 项离线 / 外部能力**：离线评估、cn-math-taxonomy 导入、
> FSRS 离线 PoC、Redis + pgvector、云解析适配器、AI 配置与模型发现。
> **§1.2 另记 Wave2（2026-12-05）的 4 项状态更新**：二进制解析链路、pgvector 读路径、
> 指标/备份/成本对账、许可证门禁。
>
> 每项都回答五个问题：**已接入什么 / 依赖什么 / 默认是否启用 / 怎么用 / 还差什么**，
> 并给出可执行的验证命令与**诚实状态**。细节文档在 [`integrations/`](integrations/)：
> [offline_evaluation](integrations/offline_evaluation.md) ·
> [cn_math_taxonomy](integrations/cn_math_taxonomy.md) ·
> [fsrs_poc](integrations/fsrs_poc.md) ·
> [redis_pgvector](integrations/redis_pgvector.md) ·
> [cloud_parse](integrations/cloud_parse.md) ·
> [ai_config](integrations/ai_config.md)。
>
> **本文的「已接入」= 代码与配置入口已在仓库落地、可离线验证**。
> 它**不代表**已连真实供应商、已在生产部署、或已通过项目书第 16 章的效果指标。
> 所有未在真实外部服务上跑过的项都在文中明确标注。

状态图例（与 [`VERIFICATION.md`](VERIFICATION.md) 一致）：

| 标记 | 含义 |
|---|---|
| ✅ | 已实现：代码、配置、测试都在仓库里，本机可离线验证 |
| 🟡 | 已实现但**未在真实外部服务实测**（真实 Redis / PG / 网关 / 供应商） |
| ⏳ | 需外部条件：真实数据、torch 等重依赖、许可证归档、厂商账号 |

---

## 1. 总表

| # | 集成 | 已接入什么 | 依赖什么 | 默认是否启用 | 怎么用 | 还差什么 | 状态 |
|---|---|---|---|---|---|---|---|
| 1 | 离线评估（`evaluation`） | `app/modules/evaluation/` 模块：`EvaluationRunner` 服务、CLI、`GET /ping`、`GET /baselines`、`POST /run`；`rule_beta` / `majority` 基线；AUC、log loss、Brier、ECE/MCE、后验覆盖率、校准单调性、三档冷启动；pyBKT / py-irt / PyEdmine 仅“探测 + 数据适配” | Python 3.12；V1 基线**零可选依赖**；可选后端登记在 `backend/requirements-eval.txt`（不进生产镜像） | 是：模块随注册器加载；可选后端未安装时对应模型 `status=skipped`，模块照常可用 | CLI `python -m app.modules.evaluation.cli --dataset ...`；HTTP `POST /api/v1/evaluation/run`（仅 admin，数据源只允许 `db` / `inline`） | 真实作答数据（≥500 条）才能出效果结论；可选后端训练、影子对比、跨学段分组属 V2 | ✅ 已实现（可选后端 skipped） |
| 2 | cn-math-taxonomy 导入 | `knowledge/importers/`：JSON / JSONL / CSV/TSV 解析、内置别名 + `--mapping` 自定义映射、**版本化幂等**（节点按 `(stage,code,graph_version)`、边按 `(from,to,relation,graph_version)`，旧版本保留）、校验清单、`--dry-run`、`source_ref` / `graph_version` / `license_ref` 溯源；CLI 与 HTTP 共用 `knowledge/service.py::write_graph`；薄入口 `scripts/import_taxonomy.py` | 上游数据文件（**仓库不内置、不镜像、不代下载**）、UTF-8 文本、已迁移的 `knowledge_nodes` / `knowledge_edges` | CLI 显式调用；不在服务启动路径；不导入题目，只导节点与先修边 | `python -m app.modules.knowledge.importers.cli --path <file> --dry-run --stage-tag middle --subject math` | 真实上游数据与版次、许可证归档、按学科抽检先修边 10%；仓库只有手写 fixture 与示例 seed | ✅ 导入器 + 版本化幂等；⏳ 真实数据未接入 |
| 3 | FSRS 离线 PoC | `backend/offline/fsrs/`：rating 映射（E1–E6 → 1–4）、序列构造、纯 Python FSRS-4.5、分箱校准、`constant` / `interval_bucket` 双基线、参数 JSON 发布门、torch 隔离扫描、CLI | 默认模式零重依赖；`--fit optimizer` 需 `fsrs-optimizer` + `torch`（`backend/requirements-offline.txt`，只装离线 venv）；只读 `attempt_events` | 否：V1 生产调度仍是 `fixed_interval`，`scheduler_poc.enabled` 保持 fail-closed；PoC 不写库、不建表 | `python -m offline.fsrs.cli --input attempts.csv --dry-run`；`--check-isolation`；`--from-sqlite db --space-id <uuid>` | `fsrs-optimizer` + torch 真实拟合未实测；PG `\copy` 未实测；`fsrs_params` 表 / 迁移 / 影子运行 / 复习量指标 / 许可证归档 | ✅ PoC 可跑（dry-run / builtin）；🟡 真实拟合未实测 |
| 4 | Redis + pgvector | `app/adapters/redis_store.py`（`build_kv`、`InMemoryKV`、`RedisKV` 惰性连接与 `health()` 探测）；`platform` kill-switch 的 Redis 镜像（三写、读序 Redis → 内存 → `config_registry`），kill-switch 视图返回实际 `kv_backend: "redis" \| "memory"`；`alembic/versions/003_pgvector_embedding_vec.py` 加 `halfvec(1024)` 真列 + HNSW 索引 | `APP_REDIS_URL` + `redis>=5,<7`（代码只 `importlib` 懒加载，没装包也能导入）；PostgreSQL 16 + pgvector 扩展 | 部分：Redis URL 为空 → `InMemoryKV`（进程内，零网络请求）；`003` 在 SQLite 下整体 no-op | 设 `APP_REDIS_URL` 后启动自动 `build_kv`；`uv run alembic upgrade head` 一次到 `005_wave2_modules` | 真实 Redis 连接 / 双写传播 / 连接池关闭；真实 PG 上 `\d+`、HNSW `EXPLAIN`、回填耗时与索引体积；双写期写路径；多 worker 下事件总线不跨进程（Redis 镜像可共享 kill-switch 开关） | 🟡 已接线 / 读路径已消费（PG `embedding_vec <=>`，SQLite 回落），未在真实服务实测 |
| 5 | 云解析适配器 | `app/adapters/parse/`：`HttpJsonParseProvider` + `ParseProviderRegistry`；四个逻辑通道（`edu_mark_agent` / `cn_doc_parse` / `general_vl` / `academic_latex`）配置槽；`base_url` / `submit_path` / `poll_path` / body 模板 / `response_map` / `status_map` 全配置驱动 | `httpx`（**当前只在 dev 依赖组**，见遗留 1）；供应商账号与 Key（只从环境变量读）；`parse_providers` 配置段 | 否：`enabled=false` 且 `live=false`，连适配器都不构建，**默认零请求** | 改 `defaults.json` 或 `spaces.settings.parse_providers`；Key 放 `api_key_env` 指向的环境变量；先 `live=false` 灰度再单 space 打开 | 未接任何真实供应商；`httpx` 需提到运行依赖；ingestion `_retry_or_fail` 未读 `retryable`；`poll` 拿不到最新配置；JSONPath 通配未实现（二进制上传/对象存储/`page_type` 已实现） | ✅ 适配器 + 二进制链路已实现（默认零请求）；⏳ 未接真实供应商 |
| 6 | AI 配置与模型发现 | `adapters/llm_gateway.py` 的 `list_models()`（进程内 60s 缓存 + `force`）；`tutor` 的 `GET /llm/models`、`GET/PUT /llm/config`、`GET /llm/health`、`GET /llm/calls`（只读账单流水）；前端 `frontend/src/modules/settings/`（`/settings` 页） | `APP_GATEWAY_BASE_URL`、`APP_GATEWAY_API_KEY`、`APP_GATEWAY_DEFAULT_MODEL`、`APP_GATEWAY_MODELS_TTL_S`；网关需提供 OpenAI 兼容 `GET /v1/models` | 是（接口与页面随应用加载）；未配置网关时返回结构化 `available=false + reason`，**不 5xx**，也不影响启动 | 环境变量填网关地址与 Key → 重启后端；前端 `/settings` 选模型并保存当前 space 配置；或直接调 `/api/v1/tutor/llm/*` | 无真实网关可测：401 / 超时 / 模型列表 / 保存校验目前只有 `httpx.MockTransport` 用例；Key 不落库、不回传（已实现） | 🟡 接口 / 页面已实现，未接真实网关实测 |

### 1.1 本轮修复同步（2026-12-04）

- **只读接口已补**：`GET /api/v1/questions/{id}/versions`、`GET .../review-events`；
  `GET /api/v1/tutor/llm/calls`（只读，不回传 prompt/response）；`GET /api/v1/platform/pii/stats`；
  kill-switch 视图新增 `kv_backend`。回归 29 例（`test_read_questions.py` 10 + `test_read_platform.py` 19）。
- **外发闸门已接线**：`platform/egress.py::ConfigEgressPolicy` 经 `EgressPolicy` 契约绑定，
  ingestion 管道与 tutor LLM 客户端在外发前校验 channel/purpose；回归 40 例
  （`test_security_egress.py`）。
- **taxonomy 已版本化**：节点/边幂等键含 `graph_version`，旧版本保留；CLI 与 HTTP 共用
  `write_graph`；30 例回归。
- **FSRS 隔离闸门已扩展**：扫描根含 `app/migrations/alembic/scripts`（178 文件），
  禁止 `offline` 导入，`.dockerignore` 排除离线物。
- **关联链路（不属于本文 6 项）**：E3 自动复测与 `review.scheduled` 回写已通
  （9 例回归，见 [`audits/README.md`](audits/README.md) §2）。
- **仍开放（原样保留，不因本轮修复而消失）**：真实 PG/Redis 连接；真实供应商/网关；
  真实 taxonomy 数据、版次与许可证；FSRS 真实拟合与 `fsrs_params` 表；
  **多 worker 下事件总线不跨进程**（进程内 `EventBus`，Redis 镜像只共享 kill-switch 开关）。

### 1.2 Wave2 集成状态更新（2026-12-05）

> 这一节只记**相对 §1 总表的变化**，不重复六项的完整口径；测试数字均为实测。
> 结论先行：**二进制解析与 pgvector 读路径从「未实现」变成「已实现但未接真实外部服务」；
> 观测/备份与许可证门禁从「没有」变成「离线可验、进 CI」**。

| 集成 | Wave2 变化（证据） | 现在的状态 | 仍未实测/未达成 |
|---|---|---|---|
| 二进制解析（原云解析缺失的一半） | `ingestion/{upload,page_type,storage}.py`：PDF/PNG/JPEG ≤20 MB、MIME 白名单、对象存储、`page_type` 四分类；`provider_disabled` 等 3 类终态进待确认（`test_ingestion_binary.py` 15 例） | ✅ 链路已实现（默认零请求） | 真实供应商仍 `enabled=false`/`live=false`；`httpx` 仍在 dev 依赖组；纠错 UI 未做 |
| pgvector 读路径 | `ingestion/retrieval.py`：关键词 + 向量 + metadata 三路召回，RRF 融合；PG 且 `embedding_vec` 已回填时走 `<=>`（HNSW-ready），SQLite/未回填回落 JSONB + 余弦；每次调用写 `retrieval_metrics` | 🟡 读路径已消费 | 真 PG 上的 `EXPLAIN`/回填/索引体积未测（CI `pg-smoke` 只验迁移与触发器）；Redis 未接真实服务 |
| 指标 / 备份 / 成本对账 | `platform/{metrics,cost}.py`、`scripts/backup.py`、`personal-ai-backup.{service,timer}`、`docs/runbooks/*`；`/api/v1/platform/metrics`、`/cost/reconcile`；`test_platform_ops.py` 33 例 | ✅ 离线可验；🟡 线上待核对 | 备份 timer 随本版上线后核对；恢复演练记录未留；无 Prometheus 服务端接入 |
| 许可证门禁 | `scripts/license_check.py`（deny-by-default，读 `docs/licenses/inventory.json` + `allowlist.json`）；CI `backend` job 内置 gate；`check_boundaries` 新增 6 条附录 D 规则（`test_license_gate.py` 13 例、`test_boundaries.py` 21 例） | ✅ 默认门禁通过（22 个直接依赖：后端 14 + 前端 8） | `--include-optional` 仍红（PyEdmine 等许可证未核实，另 8 个可选依赖）；`pip-audit` 仅 advisory；LICENSE 原文多为 `TODO` |

> 与 §1 总表的关系：总表仍按「6 项」组织（离线评估 / taxonomy / FSRS / Redis+pgvector /
> 云解析 / AI 配置），Wave2 的 4 项是**其中两项的补全 + 两项新底座**；不要因此把
> 总表的 ✅ 口径整体上调——真实外部服务仍是 🟡/⏳。

### 1.3 本地优先解析与四项审计整改（2026-12-06）

> 这一节只记**相对 §1 / §1.2 的变化**。细节见
> [`integrations/local_parse.md`](integrations/local_parse.md)。
> 结论先行：**"上传 PDF 必失败"变成"默认本地可解析"；`embedding_vec` 从"没有写入者"
> 变成"写入路径已实现（SQLite 无该列）"；定价从"空"变成"显式未知"，不再有未声明的空白。**

| 集成 | 变化（证据） | 现在的状态 | 仍未实测/未达成 |
|---|---|---|---|
| 本地文档解析（新） | `adapters/parse/local_document.py`：PDF（`pypdf` BSD-3）+ DOCX（`python-docx` MIT）；标题/表格/公式/图片/题号选项结构化；`quality.needs_cloud` 驱动升级；`parse_policy.local_first` 默认开 | ✅ 已实现并实测（`test_local_parse.py` 12 例） | 中文 PDF 真实样本、PDF 单元格级表格、公式 LaTeX、OCR 均未做（明确不做本地视觉模型） |
| 云解析升级链 | `DocumentPipeline._step_poll`：本地质量不足 → `fallback_reason="local_quality"` 转云；无云可用时保留结果标 `needs_review`，纯扫描件失败为 `needs_cloud_parse` | ✅ 已用进程内假通道验证 | 真实供应商仍未接（无 Key/价目/合规） |
| 供应商能力与成本声明 | `defaults.json` 的 `parse_providers.*` 新增 `capabilities` / `formats` / `pricing{status:"unknown"}` / `compliance{status:"unverified"}`；`estimate_credits` 仍按 `estimated_credits_per_page`（默认 null ⇒ 0） | ✅ 配置结构落地 | 真实价目、留存期与训练用途答复仍缺（外部条件） |
| `embedding_vec` 写入 | `pipeline.embed_chunk`：真实 `LLMClient.embed` → 维度校验 → JSONB +（PG）`embedding_vec` 双写；`repository.write_embedding_vec`；幂等（同模型同维度不二次调用）；失败写 `embedding_error` | 🟡 代码路径完成，SQLite 实测回落 | **未在真实 PG 上执行过 `<=>`**；无真实 embedding Key，仅有假客户端用例 |
| 定价配置 | `pricing` 从 `{}` 改为**显式未知**条目（`status:"unknown"`, `source:null`, `verified:false`）；`pricing_configured()` 改为"有可用数字才算已配置" | ✅ 语义修正 | 真实 `provider/model/task_type` 价目仍需人工核对官方页面后填入 |
| taxonomy 溯源与预设 | `seed.py` 的 `source_ref` 改为 `internal-seed@v0`（不再冒充上游）；新增 `importers/presets/cn_math_taxonomy.json` + `--preset`（`_meta` 记来源/许可/核对日期） | ✅ 已实现 | 上游真实数据、LICENSE 原文归档仍未完成 |

> 注：`httpx` 已在 `pyproject.toml` 的运行依赖组（§1 总表第 5 行"dev 依赖"的说法作废）。

---

## 2. 离线评估（`evaluation` 模块）

### 2.1 已接入什么

- **模块化**：`backend/app/modules/evaluation/`，`name = "evaluation"`，
  `depends_on = ()`，启动时只注册一个 `EvaluationRunner` 服务。它**不是** kernel 契约，
  也不进在线请求链路——`attempts` 的 Beta 估计器仍是实时状态的唯一来源。
- **V1 基线**：`rule_beta`（与 `attempts.estimator` 纯函数逐点对拍）与 `majority`。
- **指标**：AUC、log loss、Brier、ECE / MCE（带 bootstrap 区间）、后验覆盖率、
  校准单调性、Cohen's κ；冷启动三档 `seqEnd5` / `queNum5` / `double_cold` 逐字实现。
- **数据源**：`--dataset db` 从 `attempt_events` **只读**导出（独立只读镜像表，不 import
  `attempts` 内部）；也支持 JSONL / JSON / CSV。
- **HTTP**：`GET /api/v1/evaluation/ping`、`GET /baselines`、`POST /run`（admin）。
  `POST /run` 只接受 `db` / `inline`，拒绝服务器本地文件路径。
- **可选后端**：pyBKT / py-irt / PyEdmine 只做 `find_spec` 探测 + 数据格式适配；
  缺依赖或未实现训练时模型 `status=skipped` 并写 `reason`，不影响导入与启动。

### 2.2 依赖什么 / 默认是否启用

V1 基线**不需要任何可选包**（纯 Python，无 numpy / scipy / sklearn）。可选依赖只在
`backend/requirements-eval.txt`，`pyproject.toml` 不引用、`uv sync` 不安装、生产镜像没有。
默认启用的是“模块 + 两条本地基线”；可选后端默认**未安装**，因此默认输出里
`pybkt` / `py_irt` / `pyedmine` 均为 `missing` + `v1_interface_only`。

### 2.3 怎么用

```bash
cd backend

# 只跑本地基线（不需要任何可选库）
uv run python -m app.modules.evaluation.cli \
  --dataset tests/fixtures/eval_cold_start.json \
  --models rule_beta,majority --out /tmp/eval-report.json

# 从库里导出真实数据（只读；强烈建议带 --space-id，避免跨 space 导出）
uv run python -m app.modules.evaluation.cli \
  --dataset db --space-id <space-uuid> \
  --models rule_beta,majority --train-fraction 0.7 \
  --min-samples 100 --out /tmp/eval-db.json

# 看可选后端装没装（只 find_spec，不 import）
uv run python -m app.modules.evaluation.cli --check-backends
```

HTTP（需要 space 上下文；`POST /run` 还要求 owner/admin）：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/evaluation/run \
  -H "Authorization: Bearer <token>" \
  -H "content-type: application/json" \
  -d '{"dataset_source":"db","models":["rule_beta","majority"],
       "cold_start_splits":["seqEnd5","queNum5","double_cold"],
       "train_fraction":0.7,"min_samples":100}'
```

### 2.4 验证命令与状态

```bash
cd backend
uv run pytest tests/modules/test_evaluation.py -q     # 37 个用例
uv run python -m app.modules.evaluation.cli --help
uv run python -m scripts.check_boundaries             # 0 违规
uv run python -c "from app.main import create_app; print([m['name'] for m in create_app().state.registry.summary()])"
```

- 本机已跑（2026-12-04）：`--check-backends` 输出三个后端 `available=false`；
  模块清单包含 `evaluation`；测试收集 37 条。
- **当前状态：✅ 已实现**。真实数据缺失，所以“模型效果类”指标仍不能验收
  （`docs/VERIFICATION.md` 的 ❌ 项不变）；可选后端训练是 V2。

---

## 3. cn-math-taxonomy 导入

### 3.1 已接入什么

- 导入器：`backend/app/modules/knowledge/importers/`（`taxonomy.py` 解析与校验、
  `mapping.py` 字段映射、`cli.py` 入口）；薄入口 `backend/scripts/import_taxonomy.py`。
- 格式：JSON、JSONL、CSV/TSV；后缀优先，不认识时按内容嗅探。
- 映射：内置中英文别名；`--mapping mapping.json` 覆盖（键用 canonical 名，值写上游字段名，
  支持点路径与 `{"nodes":..., "edges":...}` 嵌套）。
- 幂等：节点按 `(stage_tag, code)`、边按 `(from, to, relation_type)` upsert，重复导入只更新。
- 校验：缺 id/name/stage/subject、重复 code、悬空边、自环、跨 stage 边 → 报错退出 2；
  环、缺许可证、缺 `source_ref` → 导入成功 + 警告。
- 溯源：`source_ref` / `graph_version` / `license_ref` 写到每一行。
- **仓库不内置、不镜像、不代下载上游数据**；`tests/fixtures/taxonomy_sample.*` 与
  `knowledge/seed.py` 都是手写小样本，不是真实数据集。

### 3.2 依赖什么 / 默认是否启用

依赖上游数据文件、UTF-8 编码、以及已执行 Alembic 迁移的目标库
（`knowledge_nodes` / `knowledge_edges` 必须存在；CLI 不会自动迁移）。
默认**不启用**：只有显式执行 CLI 才会工作，不在应用启动或请求链路里。

### 3.3 怎么用

```bash
cd backend

# 1) 先干跑：只解析校验，不写库
uv run python -m app.modules.knowledge.importers.cli \
  --path upstream.json --dry-run \
  --stage-tag middle --subject math \
  --source-ref 'cn-math-taxonomy@v2025.01.01' \
  --graph-version middle-math-2025.01 \
  --license-ref '许可证名称；归档见 docs/integrations/licenses/<上游名>/'

# 2) 字段名对不上时加映射
uv run python -m app.modules.knowledge.importers.cli \
  --path upstream.json --mapping mapping.json --dry-run \
  --stage-tag middle --subject math

# 3) 确认后去掉 --dry-run 真导；需要机器可读输出加 --json
```

退出码：`0` 成功（含 dry-run）、`2` 输入问题（解析/映射/校验）、`1` 其他异常。

### 3.4 验证命令与状态

```bash
cd backend
uv run pytest tests/modules/test_taxonomy_import.py -q   # 30 个用例
uv run python -m app.modules.knowledge.importers.cli --help
uv run python -m scripts.import_taxonomy --help          # 薄入口
```

- **当前状态：✅ 导入器已实现**（30 个离线用例，含幂等、dry-run、映射、错误码）。
- **⏳ 真实数据未接入**：上游文件、版次、许可证原文、先修边 10% 抽检记录都还没有；
  导入器不替你做抽检，归档要求见 [cn_math_taxonomy](integrations/cn_math_taxonomy.md) §5。

---

## 4. FSRS 离线 PoC

### 4.1 已接入什么

`backend/offline/fsrs/` 是一条完整的离线流水线：

| 文件 | 作用 |
|---|---|
| `rating.py` | 项目书 3030–3041 的 E1–E6 → 1–4 映射（含未覆盖情形的显式假设） |
| `dataset.py` / `records.py` | CSV/JSONL 载入、列别名、序列构造（排序 / 去重 / 会话合并） |
| `export.py` | `attempt_events` → CSV，只读连接（SQLite `mode=ro`，PG `\copy` 模板） |
| `builtin.py` | 纯 Python FSRS-4.5（17 参数，无 numpy / torch） |
| `calibration.py` / `baseline.py` | 分箱校准 + ECE/MCE + 两个固定间隔基线（Laplace 平滑） |
| `optimizer.py` / `params.py` | `fsrs-optimizer` 懒加载拟合 + 纯 Python 兜底；参数 JSON 发布门与原子写 |
| `isolation.py` | AST 扫描 `app/**`（含动态 import）+ 依赖清单 + Dockerfile 扫描 |
| `cli.py` | `python -m offline.fsrs.cli`，退出码 0 / 2 / 1 可供 CI 断言 |

**V1 生产调度不变**：`planning` 的 `fixed_interval` 没改，`scheduler_poc.enabled` 仍
fail-closed；PoC 不写 `due_at`、不写库、不建表。

### 4.2 依赖什么 / 默认是否启用

- 默认模式（`--dry-run` 或 `--fit builtin`）：**零重依赖**，任何装了项目依赖的机器都能跑。
- `--fit optimizer`：需要 `fsrs-optimizer` + `torch`，只登记在
  `backend/requirements-offline.txt`，只能装进独立离线 venv（如 `backend/.venv-offline`）。
- 生产镜像的唯一安装入口是 `uv sync --frozen --no-dev`，读 `pyproject.toml` + `uv.lock`；
  两者都不含 `torch` / `fsrs`，`requirements-offline.txt` 也不是 dependency-group。
- 默认**不启用**：与生产调度无任何代码路径连接。

### 4.3 怎么用

```bash
cd backend

# 只验证流程（不拟合、不 import torch/fsrs）
uv run python -m offline.fsrs.cli --input attempts.csv --dry-run --out /tmp/fsrs-out

# 纯 Python 兜底拟合（不碰 torch，但不是生产参数来源）
uv run python -m offline.fsrs.cli --input attempts.csv --fit builtin --out /tmp/fsrs-out

# 从 SQLite 只读导出再跑（PG 用 export.py 里的 \copy 模板）
uv run python -m offline.fsrs.cli --from-sqlite dev.db --space-id <uuid> --out /tmp/fsrs-out

# 隔离证明
uv run python -m offline.fsrs.cli --check-isolation
```

`--check-isolation` 本机实测输出（2026-12-04）：`app/** 167 个文件 + migrations/** 1 +
alembic/** 4 + scripts/** 6，共 178 个文件，无 torch/fsrs/offline import；
pyproject/uv.lock 无 torch/fsrs；Dockerfile 未引用 requirements-offline.txt；
.dockerignore 已排除 offline/ 与 requirements-*.txt`，退出码 0。

### 4.4 验证命令与状态

```bash
cd backend
uv run pytest tests/offline/test_fsrs_poc.py -q    # 73 个用例
uv run python -m offline.fsrs.cli --check-isolation
uv run python -m offline.fsrs.cli --help
uv run python -m scripts.check_boundaries
```

- **当前状态：✅ PoC 可跑**（dry-run 与 builtin 拟合在无 torch 机器上跑通，73 个用例覆盖
  映射、序列、校准、基线、发布门与隔离）。
- **🟡/⏳ 未实测**：`fsrs-optimizer` + torch 真实拟合、PG `\copy`、
  `fsrs_params` 表与迁移、影子运行与异常回退演练、复习量对比指标、许可证归档。
  详见 [fsrs_poc](integrations/fsrs_poc.md) §12。

---

## 5. Redis + pgvector

### 5.1 已接入什么

**Redis（`app/adapters/redis_store.py`）**

- `build_kv(settings)` 是应用启动的唯一工厂：`APP_REDIS_URL` 为空 → `InMemoryKV`；
  有值 → `RedisKV` 并 `health()` 探测一次，失败只 `logger.warning` 后降级为进程内 KV。
- `RedisKV` 惰性连接（构造零 I/O，首次操作才建池）；`InMemoryKV` 语义对齐
  （`set(ex=)` 过期、原子 `incr`、最小 pipeline）。
- 代码不 import 顶层 `redis`，只在默认客户端工厂里 `importlib.import_module("redis.asyncio")`；
  没装包时模块仍可导入，第一次连接才抛 `RedisUnavailable`。
- `platform` 的 kill-switch 镜像：`set_killswitch` 内存 → Redis → `config_registry` 三写；
  `is_killed` 读序 **Redis → 进程内存 → `config_registry`**；Redis 只能增加拦截，
  不会掩盖内存/DB 已打开的开关。键：`killswitch.all_writes`、`killswitch.tool.<name>`、
  `killswitch.agent.<name>`、`killswitch.space.<uuid>`，值为 `"1"`/`"0"`，不设 TTL。
- `killswitch_state` 新增只读字段 `redis_enabled` / `redis_mirror`。

**pgvector（`alembic/versions/003_pgvector_embedding_vec.py` + `ingestion/retrieval.py`）**

- 迁移链：`6551151e80a5 → 002_postgres_hardening → 003_pgvector_embedding_vec →
  004（诊断与排程）→ 005_wave2_modules`。本机 `uv run alembic heads` 实测输出
  `005_wave2_modules (head)`；`003` 已不是 head。
- PG 上：`CREATE EXTENSION IF NOT EXISTS vector`（缺失只 NOTICE）→
  `knowledge_chunks.embedding_vec halfvec(1024)`（可空）→ HNSW 索引
  `ix_pg_knowledge_chunks_embedding_vec_hnsw`（`m=16, ef_construction=128`）。
- SQLite 上：整个 revision no-op，不新增表/列。
- **读路径（Wave2）**：`POST /api/v1/ingestion/retrieval/search` 做关键词 + 向量 + metadata
  三路召回并 RRF 融合；PG 且 `embedding_vec` 已回填时走
  `ORDER BY embedding_vec <=> CAST(:query_vec AS halfvec) LIMIT k`（HNSW-ready），
  SQLite / 未回填库回落 JSONB `embedding` + Python 余弦。每次调用写
  `retrieval_metrics`（route / latency / result_count / cached），查询走空间前缀缓存。
  `embedding_vec` 仍登记在 `alembic/env.py` 的 `PG_ONLY_COLUMNS`，避免 autogenerate 生成 drop。

### 5.2 依赖什么 / 默认是否启用

- Redis：`redis>=5,<7` 已在主依赖；`APP_REDIS_URL` 为空时**不发任何网络请求**，
  行为与接线前完全一致。`.env.example` 里给了一个本地 URL 示例，填了但连不上时只降级。
- pgvector：只有真实 PostgreSQL + `vector` 扩展才生效；SQLite 下落回 JSONB + Python 余弦。
- 默认：Redis 是“可选加速/共享层”；pgvector 列是**可选读路径**（有则用、无则回落），
  **都不是 V1 的事实来源**。

### 5.3 怎么用

```bash
cd backend

# Redis：设 URL 即可，启动时自动 build_kv
export APP_REDIS_URL='redis://:<password>@127.0.0.1:6379/0'
# PowerShell: $env:APP_REDIS_URL = "redis://127.0.0.1:6379/0"

# pgvector：在有 PG 的机器上升级到头（003 建列/索引，004/005 继续加表）
export APP_DATABASE_URL='postgresql+asyncpg://user:pass@localhost:5432/appdb'
uv run alembic upgrade head

# 混合检索（需要 space token）：PG 已回填时自动走 embedding_vec，否则回落 JSONB
curl -X POST http://127.0.0.1:8000/api/v1/ingestion/retrieval/search \
  -H "Authorization: Bearer <token>" -H "content-type: application/json" \
  -d '{"query":"一元二次方程","top_k":8}'
curl "http://127.0.0.1:8000/api/v1/ingestion/retrieval/metrics" -H "Authorization: Bearer <token>"
```

### 5.4 验证命令与状态

```bash
cd backend
uv run pytest tests/modules/test_redis_vector.py tests/modules/test_variant_vector.py -q   # 28 + 19 例
uv run python -m scripts.check_boundaries
uv run alembic heads                                   # 期望 005_wave2_modules (head)
uv run alembic upgrade head                            # SQLite 下 003 为 no-op

# 工厂降级语义（无 Redis 也应成功）
uv run python -c "
import asyncio
from app.adapters.redis_store import build_kv, InMemoryKV
kv = asyncio.run(build_kv(None))
print(type(kv).__name__, asyncio.run(kv.health()), isinstance(kv, InMemoryKV))
"
```

- 本机已跑（2026-12-05）：`alembic heads` = `005_wave2_modules (head)`；
  边界门禁 0 违规（234 文件）；kill-switch 视图返回 `kv_backend`；
  `retrieval_metrics` 有表与读写用例。
- **当前状态：🟡 已接线 / 读路径已消费，未在真实服务实测**。
  未实测：真实 Redis 连接与 `killswitch.*` 双写/多 worker 传播/连接池关闭；
  真实 PG 上 `\d+ knowledge_chunks`、HNSW `EXPLAIN`、回填耗时与索引体积。
  详见 [redis_pgvector](integrations/redis_pgvector.md) §2.6。

---

## 6. 云解析适配器

### 6.1 已接入什么

- `app/adapters/parse/`：`base.py`（契约与异常）、`config.py`（`ProviderHttpConfig`）、
  `http_json.py`（通用 HTTP JSON 适配器）、`mapping.py`（JSONPath 子集与状态映射）、
  `registry.py`（按配置解析通道）、`text_passthrough.py`（本地文本兜底）。
- 配置驱动：`parse_providers.<channel>` 下的 `base_url` / `submit_path` / `poll_path` /
  `submit_method` / `submit_body_template` / `response_map` / `status_map` /
  `auth_scheme` / `api_key_env` / `timeout_s` / `max_polls` 全部来自配置，
  业务代码只认逻辑通道名（`edu_mark_agent` / `cn_doc_parse` / `general_vl` / `academic_latex`）。
- **Key 只从环境变量读**：配置里写的是变量名（如 `CN_DOC_PARSE_API_KEY`），
  Key 值不进 `defaults.json`、不进镜像、不进日志（query 鉴权有日志脱敏 Filter）。
- **默认零请求**：三条结构性保证——`enabled=false` 不构建适配器；
  缺 `base_url` 抛 `missing_endpoint`；`live=false` 时 `submit`/`poll` 第一行抛
  `ProviderDisabled("not_live")`。
- 不重试、不 sleep，只用 `retryable` 标记告诉上层；`external_id` 缺失按非重试处理，
  避免重复计费；未知状态按 `max_polls` 收敛为 `failed`。
- **二进制上传（Wave2）**：`ingestion/{upload,page_type,storage}.py` 负责 PDF/PNG/JPEG
  ≤20 MB 的 inline/对象存储落盘与 `page_type`（text/scan/photo/mixed）分类；
  适配器仍只在 `live=true` 时被调用，`provider_disabled` 的终态会把任务送进
  `pending_confirmations(kind=parse_failure)`，不会静默丢件。

### 6.2 依赖什么 / 默认是否启用

依赖 `httpx`（**当前只在 dev 依赖组**，见下方遗留 1）、供应商账号与 Key、以及
`parse_providers` 配置段。默认 `enabled=false` + `live=false`：四个默认通道在
`defaults.json` 里都是空 `base_url`、`live: false`、`enabled: false`，
**没有任何真实厂商域名或 Key**，因此默认零请求。

### 6.3 怎么用

1. 读条款、核对出域/定价/数据留存（清单见 [cloud_parse](integrations/cloud_parse.md) §7）；
2. 填 `parse_providers.<channel>` 的 `base_url` / 路径 / 模板 / 映射，**`live` 保持 `false`**；
3. `api_key_env` 写变量名，变量值放部署环境 secret；
4. 用抓包样例写 `MockTransport` 用例，`uv run pytest tests/adapters -q` 全绿；
5. `enabled=true` + `live=false` 灰度（行为应为 `provider_disabled`）；
6. 只对一个测试 space 打开 `live=true` 跑一次不含真实学生信息的样本；
7. 确认后写默认配置；回滚只需 `live=false` / `enabled=false`，下一次调用即生效。

### 6.4 验证命令与状态

```bash
cd backend
uv run pytest tests/adapters/test_cloud_parse.py -q    # 47 个用例，全部 MockTransport
uv run python -c "from app.main import create_app; create_app(); print('app ok')"
```

- **当前状态：✅ 适配器 + 二进制上传/分类/待确认已实现（默认零请求）；⏳ 未接真实供应商**。
- 已知遗留：`httpx` 需提到运行依赖才能真实外发；ingestion 的 `_retry_or_fail` 未读
  `retryable`（4xx 仍会消耗 `max_attempts`）；`poll` 协议拿不到最新配置，
  `live` 热更只对下一次 `submit` 生效；JSONPath 通配仍未实现（对象存储直传已实现）。
  详见 [cloud_parse](integrations/cloud_parse.md) §10。

---

## 7. AI 配置与模型发现

### 7.1 已接入什么

- 适配器：`app/adapters/llm_gateway.py` 的 `list_models()` —— 读网关
  `GET /v1/models`（OpenAI 兼容 `{"data":[...]}`），进程内 60s 缓存，`force=true` 绕过；
  失败不抛 500，返回结构化 `available=false + reason + hint`。
- 后端接口（挂在 `/api/v1/tutor`，需 space 上下文）：
  - `GET /llm/models?force=false`：任一 space 成员可读，**不返回 Key**，只给 `api_key_configured` 布尔；
  - `GET /llm/config`：仅 owner/admin，普通成员 403 `admin_required`；
  - `PUT /llm/config`：仅 owner/admin，网关可达时校验 `model_alias ∈ /v1/models`
    （不在 → 422 `unknown_model` 并附可用列表）；网关不可达时允许保存并返回 `warning`；
  - `GET /llm/health`：网关健康视图；
  - `GET /llm/calls`：只读账单流水（分页 + 月份过滤，**不回传 prompt/response**）。
- 前端：`frontend/src/modules/settings/`（`/settings`，导航 order=90）——网关连接只读展示、
  模型刷新/强制刷新、当前 space 配置编辑、运行状态；**刻意没有 Key 输入框**。
- 稳定错误码：`admin_required`(403)、`unknown_model`(422)；
  `reason`：`gateway_not_configured` / `gateway_unreachable` / `gateway_timeout` /
  `gateway_unauthorized` / `gateway_http_error` / `gateway_bad_payload`。

### 7.2 依赖什么 / 默认是否启用

需要你自己填的环境变量（改完**重启后端**）：

| 变量 | 作用 | 是否必填 |
|---|---|---|
| `APP_GATEWAY_BASE_URL` | 自建网关根地址（不要带 `/v1`） | 必填，否则模型发现不可用 |
| `APP_GATEWAY_API_KEY` | 网关 Key，只读环境变量 | 网关要求鉴权时必填 |
| `APP_GATEWAY_DEFAULT_MODEL` | 默认模型别名（设置页高亮） | 可选 |
| `APP_GATEWAY_MODELS_TTL_S` | `/v1/models` 进程内缓存秒数，`0` = 不缓存 | 可选，默认 60 |

接口与页面默认随应用加载；但**未配置网关**时只返回 `available=false`，不会让应用启动失败。
Key 不落库、不经 API 返回、不写日志。

### 7.3 怎么用

```bash
# .env（从 .env.example 复制）
APP_GATEWAY_BASE_URL=http://127.0.0.1:8001
APP_GATEWAY_API_KEY=sk-xxxx
APP_GATEWAY_DEFAULT_MODEL=tutor_main
APP_GATEWAY_MODELS_TTL_S=60
# 重启后端后，打开前端 /settings，或在命令行验证：
curl "http://127.0.0.1:8000/api/v1/tutor/llm/models?force=true" \
  -H "Authorization: Bearer <token>"
```

### 7.4 验证命令与状态

```bash
cd backend
uv run pytest tests/modules/test_ai_config.py -q     # 21 个用例，httpx.MockTransport
uv run python -m scripts.check_boundaries

cd ../frontend
pnpm typecheck && pnpm build
```

- **当前状态：🟡 接口 / 页面已实现，未接真实网关实测**。模型成功 / 401 / 超时 /
  传输错误 / 坏 JSON / 未配置 / 缓存 / `force` / 权限 / `unknown_model` 都有离线用例，
  但**没有对真实网关跑过**；前端构建不在本文验证范围（见 `docs/VERIFICATION.md` §0）。

---

## 8. 未实测 / 需外部条件汇总（不要漏报）

| 项 | 状态 | 缺什么 |
|---|---|---|
| 离线评估的真实效果指标 | ⏳ | ≥500 条真实作答数据；pyBKT / py-irt / PyEdmine 未安装 |
| taxonomy 真实数据导入 | ⏳ | 上游文件与版次、许可证归档、先修边 10% 抽检 |
| FSRS 真实拟合 | ⏳ | `fsrs-optimizer` + torch（离线 venv）；PG `\copy` 未实测 |
| FSRS V2 接入 | ⏳ | `fsrs_params` 表/迁移、影子运行、复习量指标、许可证白名单 |
| 真实 Redis | 🟡 | 连接、`killswitch.*` 双写与多 worker 传播、连接池关闭 |
| 真实 PG + pgvector | 🟡 | `\d+`、HNSW `EXPLAIN`、回填耗时与索引体积、双写期写路径 |
| 真实云解析供应商 | ⏳ | 厂商账号/Key、条款核对、`httpx` 运行依赖、灰度样本（二进制上传/对象存储/`page_type` 已就绪） |
| 真实 AI 网关 | 🟡 | 自建网关地址与 Key；模型列表/401/超时目前只有 MockTransport |
| 多 worker 事件投递 | 🟡 | `EventBus` 进程内，不跨进程；多 worker 各自订阅，靠 `tasks` 唯一约束/幂等兜底（V1 范围外） |
| taxonomy 真实数据 | ⏳ | 上游文件与版次、许可证归档、先修边 10% 抽检（导入器与版本化幂等已就绪） |
| 真实 PG 上的 pgvector 读路径 | 🟡 | 列/索引/查询已就绪；`EXPLAIN`、回填、索引体积与 `pg-smoke` 实跑未做（CI 已配置） |
| 指标 / 备份 / 恢复演练 | 🟡 | `/metrics` 与 `scripts.backup` 离线可验；线上 timer、Prometheus 抓取、恢复演练记录未做 |
| 许可证门禁的完整归档 | 🟡 | 默认门禁 22 个直接依赖通过；可选 8 个（PyEdmine 等）与 LICENSE 原文归档仍 `TODO`，`pip-audit` 仅 advisory |

---

## 9. 统一自检（本机可跑，不启动服务）

```bash
cd backend
uv run python -m scripts.check_boundaries                  # 0 违规（234 文件，含 6 条附录 D 规则）
uv run pytest -q                                           # 全量：1101 passed / 7 skipped
uv run pytest tests/modules/test_evaluation.py \
  tests/modules/test_taxonomy_import.py \
  tests/offline/test_fsrs_poc.py \
  tests/modules/test_redis_vector.py \
  tests/adapters/test_cloud_parse.py \
  tests/modules/test_ai_config.py -q                       # 6 项集成专项：236 条
uv run pytest tests/modules/test_event_wiring.py \
  tests/modules/test_attempts_http.py \
  tests/modules/test_read_questions.py \
  tests/modules/test_read_platform.py \
  tests/modules/test_security_egress.py -q                 # 早期修复回归：107 条（9+29+10+19+40）
uv run pytest tests/modules/test_ingestion_binary.py \
  tests/modules/test_platform_ops.py \
  tests/modules/test_variant_vector.py -q                  # Wave2 集成相关：15 + 33 + 19 条
uv run alembic heads                                       # 005_wave2_modules (head)
uv run python -m scripts.license_check                     # PASS（默认 22 个直接依赖）
uv run python -m offline.fsrs.cli --check-isolation
uv run python -m app.modules.evaluation.cli --check-backends
```

> 以上命令都**不需要**启动 uvicorn、Redis、PostgreSQL 或任何外部供应商。
> 需要真实服务的验证在各项 §“还差什么”里，只写给你自己的环境执行。

---

## 10. 维护约定

1. **状态只升不猜**：某项从 🟡 变 ✅，必须有本机可复跑的命令与输出；没有实测证据就保持 🟡/⏳。
2. **改代码必须同步本文与细节文档**：例如 `rating.py` 口径变化要同步
   [fsrs_poc](integrations/fsrs_poc.md) §2/§5 与测试；`parse_providers` 字段变化要同步
   [cloud_parse](integrations/cloud_parse.md) §3。
3. **不把“接口存在”写成“能力已上线”**：本文所有 ✅ 都限定在“代码 + 离线验证”，
   与 `README.md` 的「当前状态（诚实版）」保持同一口径。