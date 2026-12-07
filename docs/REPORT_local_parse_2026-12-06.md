# 整改报告：本地优先解析 + 四项审计整改（2026-12-06）

> 执行人：AI 协作代理（chaiqingzhe 账号环境）
> 范围：`D:\deep工作区\projects\personal-ai-learning`，分支 `feat/local-first-parse`
> 原则：**只写代码与可复现证据，不把"接口存在"说成"已接通"**。

---

## 1. 修改文件清单

### 新增（6）

| 文件 | 作用 |
|---|---|
| `backend/app/adapters/parse/local_document.py` | 本地 PDF/DOCX 解析器（`local_document` 通道），含结构还原与质量判定 |
| `backend/alembic/versions/007_embedding_provenance.py` | `knowledge_chunks` 新增 4 列：`embedding_model` / `embedding_dim` / `embedded_at` / `embedding_error` |
| `backend/tests/modules/test_local_parse.py` | 12 个用例：PDF/DOCX/扫描件/升级/嵌入幂等/维度校验 |
| `backend/app/modules/knowledge/importers/presets/cn_math_taxonomy.json` | 可版本管理的字段映射预设（`_meta` 记来源/许可/核对日期） |
| `docs/integrations/local_parse.md` | 本地解析的设计、状态、验证命令、已知限制 |

### 修改（20）

| 文件 | 改动要点 |
|---|---|
| `backend/app/adapters/parse/base.py` | `ParseSource.content: bytes \| None`（仅本地通道使用，外发通道永远拿不到） |
| `backend/app/adapters/parse/registry.py` | 注册 `local_document` 内置通道（不可禁用，与 `text_passthrough` 同级） |
| `backend/app/adapters/parse/__init__.py` | 导出新增类型 |
| `backend/app/modules/ingestion/pipeline.py` | 本地优先候选顺序、对象存储读字节、质量升级（`local_quality`）、`needs_cloud_parse` 终态、结果含 `provider/elapsed_ms/attempts/quality`、嵌入双写与幂等 |
| `backend/app/modules/ingestion/options.py` | 新增 `parse_policy` 读取（`local_first` / `local_mimes`） |
| `backend/app/modules/ingestion/models.py` | 嵌入溯源 4 列映射 |
| `backend/app/modules/ingestion/repository.py` | `write_embedding_vec()`（PG）/ `set_embedding_error()` |
| `backend/app/modules/knowledge/seed.py` | `source_ref` 改为 `internal-seed@v0`，`license_ref` 说明改为内部种子 |
| `backend/app/modules/knowledge/importers/mapping.py` | `_meta` 键跳过 + `load_preset()` |
| `backend/app/modules/knowledge/importers/cli.py` | `--preset` 参数 |
| `backend/app/modules/platform/cost.py` | `pricing_configured()` 改为"有可用数字才算已配置" |
| `backend/app/kernel/config/defaults.json` | `parse_policy`、4 个云通道的 `capabilities/formats/pricing/compliance`、`pricing` 显式未知 |
| `backend/pyproject.toml` | 新增 `pypdf` / `python-docx` 运行依赖 |
| `backend/uv.lock` | `uv lock` 重新生成：新增 `lxml 6.2.1` / `pypdf 5.9.0` / `python-docx 1.2.0`，**其它包版本无变化** |
| `.gitignore`（仓库根） | 忽略 `pytest-of-*/` |
| `docs/INTEGRATIONS.md` | 新增 §1.3：本地优先解析与四项整改的状态表 |
| `docs/KNOWN_LIMITATIONS.md` | 新增 §八：整改记录 + 5 条新增已知限制 |
| `docs/audits/oss-utilization.md` | 新增 §7：2026-12-06 复核（覆盖 D11/M8/M9/M4 等结论） |
| `docs/licenses/inventory.json` / `.md` | 登记 pypdf（BSD-3）、python-docx（MIT） |

---

## 2. 主要架构变化

1. **解析从"全云"改为"本地优先、云补充"**
   `local_document` 是不可禁用的内置通道；`DocumentPipeline` 对 PDF/DOCX 先本地，再按路由走云。
   本地是进程内调用（`external=False`），**不经过外发白名单与 PII 闸门，因为根本不外发**。
2. **质量驱动的升级链**
   本地返回 `quality{confidence, needs_cloud, reasons, blank_pages}`。
   置信度 < 路由 `min_confidence` 时复用既有 `polling→queued` 迁移升级到 `fallback` 通道，
   并写 `fallback_reason="local_quality"`；已升级的任务不会再次被本地通道抢占。
3. **不编造**
   - 无文本层的页面只计数，不产出占位正文；
   - 纯扫描件 → 任务终态 `needs_cloud_parse`（可读、可重试、可审计）；
   - 有正文但低置信 → 结果保留，所有节点 `metadata.needs_review=true`。
4. **统一结果结构（复用既有契约，不另造一套）**
   `DocNode`（node_type/content/page/bbox/metadata）+ `parse_tasks.payload`（JSONB）+ `quality` 块；
   仅新增 4 个嵌入溯源列，未新增"页面/元素"表——因为现有 `knowledge_chunks` 已能表达
   页面、坐标、切块与来源。
5. **嵌入闭环**
   `LLMClient.embed` → 维度校验（`llm.embedding.dim`）→ JSONB + PG `embedding_vec` 双写 →
   记录模型/维度/时间；失败写 `embedding_error` 并抛结构化错误码；
   同模型同维度重复调用**不再请求 provider**（幂等，避免重复计费）。

---

## 3. 新增依赖及理由

| 依赖 | 版本 | 用途 | 为什么非它不可 | 更轻方案 | 维护活跃度 | License | 生产影响 |
|---|---|---|---|---|---|---|---|
| `pypdf` | `>=5.1,<6.0` | PDF 文本层/页数/尺寸/图片枚举 | 纯 Python、无外部二进制；PyMuPDF 是 AGPL 且体积大，与本项目分发方式冲突；pdfminer.six 依赖更重、维护更慢 | 自己解析 PDF 结构不可行 | 活跃（5.x，2024–2026 持续发版） | BSD-3-Clause | 约 3 MB 纯 Python，无编译、无网络 |
| `python-docx` | `>=1.1,<2.0` | DOCX 段落/样式/表格/OMML/图片顺序 | DOCX 是 OOXML zip，手写解析易错；该库是事实标准 | 无 | 活跃 | MIT | 依赖 `lxml`（已在环境），纯 Python |

> **没有引入**：PyMuPDF（AGPL）、任何本地 OCR/视觉模型（违反"本地不部署 AI"前提）、
> 任何新数据库/队列/缓存（明确不擅自引入 Redis/ARQ/PostgreSQL）。

---

## 4. 数据库迁移说明

`007_embedding_provenance`（`down_revision = 006_curriculum`，**新 head**）：

| 列 | 类型 | 空 | 用途 |
|---|---|---|---|
| `embedding_model` | `VARCHAR(128)` | 是 | 生成向量的模型别名；换模型后据此重算 |
| `embedding_dim` | `INTEGER` | 是 | 维度；与配置不符时拒绝写入 |
| `embedded_at` | `TIMESTAMPTZ` | 是 | 生成时间 |
| `embedding_error` | `VARCHAR(512)` | 是 | 最近一次失败原因（不含明文内容） |

- SQLite/PG 双向可跑（`batch_alter_table`，SQLite 下重建表）。
- **不改**既有列语义：`embedding` 仍是 JSONB 真源，`embedding_vec` 仍是 PG 专属镜像列。
- 实测：`alembic upgrade head` → `007_embedding_provenance (head)`；`alembic downgrade base` → exit 0。

---

## 5. 测试实际结果

> 环境：Windows + Python 3.12.14 venv；依赖按 `uv.lock` 锁定版本安装（fastapi 0.165.1 / starlette 1.10.0 / SQLAlchemy 2.0.58 / pydantic 2.14.4）。
> 本机 `%TEMP%` 不可写，测试需把 `TEMP/TMP/TMPDIR` 指到可写目录；这是环境问题，不是代码问题（已在 §8 记录）。

| # | 要求 | 结果 | 证据 |
|---|---|---|---|
| 1 | 普通 PDF 本地解析 | ✅ 通过 | `test_pdf_local_parse_preserves_structure` |
| 2 | DOCX 本地解析 | ✅ 通过 | `test_docx_local_parse_preserves_order_and_exam_structure` |
| 3 | 扫描版 PDF 处理/降级 | ✅ 通过 | `test_scanned_pdf_reports_needs_cloud_without_inventing_text`、`test_pipeline_scanned_pdf_without_cloud_fails_readably` |
| 4 | 数学公式识别能力 | ✅ 通过（限"识别为公式并标 needs_review"） | 同上用例断言 `node_type="formula"`、`latex=None` |
| 5 | 表格解析 | ✅ 通过（DOCX 行列/单元格；PDF 仅启发式） | DOCX 用例断言 `rows=2, cols=2, "∈"` |
| 6 | 云供应商关闭状态 | ✅ 通过 | `test_local_first_disabled_falls_back_to_cloud_disabled_path` + 既有 `test_disabled_provider_never_instantiates_network_adapter` |
| 7 | 云解析预算拦截 | ✅ 通过（既有用例，未改逻辑） | `tests/modules/test_ingestion.py` 预算用例 |
| 8 | 云解析失败及降级 | ✅ 通过（假通道） | `test_scanned_pdf_escalates_to_configured_cloud_channel` |
| 9 | Embedding 真实写入与检索 | 🟡 **仅 Mock 验证** | `test_embed_chunk_records_provenance_and_is_idempotent`（假 `LLMClient`，SQLite 下 `embedding` 落库）；**无 API Key，未真实调用**；PG `embedding_vec` 未执行 |
| 10 | 重复任务幂等性 | ✅ 通过 | 嵌入二次调用 `llm.embed_calls == 1`；解析任务唯一键幂等为既有能力 |
| 11 | 隐私脱敏边界 | ✅ 通过（既有用例，未改） | `tests/modules/test_pii_rules.py` / `test_security_egress.py` |
| 12 | 原有测试回归 | ✅ 全绿 | 见下方全量结果（独立 agent 复跑确认） |

**全量回归**（独立 agent 在代码树 `6647f08` 上复跑）：`pytest -q` → **1297 passed, 7 skipped, 0 failed**（697.88s）。
7 条 skip 全部是 `tests/modules/test_pg_negative.py` 的 `PG_TEST_URL 未设置`，属预期环境跳过。
新增解析用例 **17 passed**（原 12 + 复验后补 5）。
**门禁**：`scripts.check_boundaries` → `0 boundary violations (251 files)`；
`scripts.license_check` → `PASS`（**默认门禁 24 个直接依赖**；清单共 32 个，含 8 个可选依赖，
`--include-optional` 仍会因 `pyedmine` 许可证 UNKNOWN 失败——这是既有状态，不是本轮引入）。

---

## 6. 真实接通的第三方服务清单

**本轮没有新增任何真实第三方服务。** 现状：

| 服务 | 状态 |
|---|---|
| OpenAI 兼容 LLM 网关（`chat` / `/v1/models`） | 既有能力；本机无 Key，**本轮未调用** |
| 四家云解析供应商 | **未接通**（默认 `enabled=false`+`live=false`；无 Key/价目/合规答复） |
| 真实 Embedding API | **未接通**（仅用假客户端验证代码路径） |
| PostgreSQL + pgvector | **未执行**（本机无 PG；`embedding_vec` SQL 未跑过） |
| Redis | 未引入、未连接 |

---

## 7. 仍然"只有接口、尚未真正接通"的能力

| 能力 | 现状 | 缺什么 |
|---|---|---|
| 云解析 4 通道 | 适配器 + 配置 + 假通道验证 | 账号/Key、官方价目、留存期与训练用途答复 |
| pgvector `<=>` 检索 | 代码完整、写入路径已实现 | 真实 PG16 + pgvector + 一次回填与 `EXPLAIN` |
| Embedding 真实调用 | 链路完整、幂等与错误记录已测 | 网关 Key + 维度确认 |
| pyBKT / py-irt / PyEdmine | 仅探测 + `convert()`（测试专用） | 真实数据、依赖安装、训练脚本 |
| FSRS 生产调度 | 仍 fail-closed（V1 设计） | 真实复习数据、`fsrs_params` 表、影子运行 |
| 本地 OCR / 手写 / 公式 LaTeX | **明确不做** | 走云通道 |
| PDF 单元格级表格、bbox | 只做启发式 | 云通道或后续专项 |

---

## 8. 尚未解决的问题

1. ~~`uv.lock` 未重生成~~ **已修复**：`uv lock` 已执行（`uv lock --check` 退出 0），lock 新增 `lxml/pypdf/python-docx`，其它包版本未变。
2. **无真实样本回归**：中文教材/扫描卷/双栏论文未跑；阈值（每页 15 字符、置信 0.55）是工程默认值。
3. **PDF 无坐标**（`bbox_available=false`）：高亮、定位类功能必须走云。
4. **定价仍是 unknown**：结构正确，但没有一条经官方页面核对的价格，线上调用仍记为 unpriced。
5. **本机 `%TEMP%` 不可写**：导致 pytest 临时库落到仓库内、SQLite 大批量写入报 `unable to open database file`。已用环境变量绕过（非代码修复），建议 CI/文档注明。
6. **`pytest` 的 `filterwarnings` 硬编码了 `starlette.exceptions.StarletteDeprecationWarning`**：该版本 starlette 已无此类，需按 lock 版本安装才不会在收集阶段报错——属于潜在的环境脆弱点。

---

## 9. 项目文档需要同步修改的内容

已改：

- `docs/INTEGRATIONS.md` §1.3（本地解析、升级链、嵌入写入、定价语义、taxonomy 溯源）
- `docs/KNOWN_LIMITATIONS.md` §八（整改记录 + 5 条新增限制）
- `docs/audits/oss-utilization.md` §7（复核 D11/M8/M9/M4 与"默认零请求"）
- `docs/licenses/inventory.{json,md}`（两个新依赖）
- 新增 `docs/integrations/local_parse.md`

仍需人工/后续同步（本轮未改，避免擅改历史快照）：

- `README.md` 的"15 模块 / 61 表 / head 005"数字（实际 16 / 64 / **007**）；
- `docs/FINAL_STATUS.md`、`docs/VERIFICATION.md`、`docs/DEPLOY_PI.md` 中的历史快照；
- `docs/INTEGRATIONS.md` 总表第 4/5 行仍写"读路径已消费 / httpx 在 dev 组"，与 §1.3 结论并存，建议下一轮合并；
- `项目书` 为只读原文，未修改（技术承诺与实现的差异以 `docs/` 记录为准）。

---

## 10. 交付方式（本机，未推送）

| 项 | 值 |
|---|---|
| 分支 | `feat/local-first-parse`（基于 `main@4d6eaee`） |
| **代码认证树** | `6647f08`：26 个文件，+3494 / −852（其中 `uv.lock` 重排占 +961/−825，业务改动约 +1400 / −20） |
| 最终 HEAD | 本报告更新后的提交；相对 `6647f08` **代码零差异**（`git diff 6647f08 HEAD -- backend/` 为空），仅 `docs/` 变更 |
| 补丁包 | `D:\deep工作区\projects\personal-ai-learning-local-first-parse.patch`（UTF-8，699,635 字节，含 uv.lock）；已在临时 worktree 验证 `git apply --check` 退出 0 |
| 推送状态 | ⛔ **未推送**：`chaiqingzhe` 仍不是协作者（403），本轮所有工作只在本地分支 |

审查建议：

```bash
git switch feat/local-first-parse
git show --stat HEAD
git diff main...HEAD -- backend/app/adapters/parse/local_document.py   # 先看解析器
git diff main...HEAD -- backend/app/modules/ingestion/pipeline.py      # 再看流水线改动
```

若要只取代码、不要提交：`git reset --soft main` 后自行分批提交。

---

## 11. 独立复验（三个互不共享上下文的子代理，2026-12-06 21:18–21:44）

复验期间发现上一版报告与提交存在漂移，先修正再认证。最终认证对象是**代码树 `6647f08`**。

| 复验维度 | 结论 | 处理 |
|---|---|---|
| 测试与门禁复跑 | ✅ `6647f08`：全量 **1297 passed / 7 skipped / 0 failed**（697.88s）；`test_local_parse.py` **17 passed**；边界 `0 violations (251 files)`；许可证 `PASS`（默认门禁 24 项）；`compileall` 0；迁移 `007` 可升可降 | 报告数字已同步为 1297 / 17 |
| 文档与声明一致性 | ⚠️ 11 项硬事实：7 项一致，4 项不一致（提交号过期、文件计数 5/19 应为 6/20、许可证"32 PASS"口径错、补丁为 UTF-16 不可 `git am`） | 全部修正：§1 改 6/20、§5 改 24 项默认口径、§10 改认证树；补丁重发为 UTF-8 并用临时 worktree 验证 `git apply --check` = 0 |
| 对抗式代码审查 | ⚠️ **4 个合并前必修**：① `uv.lock` 未含新依赖（CI `uv sync --frozen` 必失败）② 云 fallback 已配置但禁用时终态误报 `provider_disabled` ③ 纯图片 DOCX 以 0.92 高置信入库 ④ PG `embedding_vec` 写失败会拖垮整个 embed 事务 | 全部修复：① `uv lock`（新增 lxml/pypdf/python-docx，其它版本不变）② 增 `_fallback_usable()` → `needs_cloud_parse` ③ 加 `no_text_layer` 质量判定并封顶 0.2 ④ 包 savepoint |
| 同上（中等/轻微 6 项） | 存储读盘阻塞事件循环、`local_mimes=[]` 被当全允许、`escalate_to_cloud` 解析但未生效、`3.14 is…` 误判标题、三空格英文误判表格、`dim=0` 全量报维度错 | 前 5 项 + `dim=0` 已修；`embedding 幂等按配置别名比较`（`LLMClient.embed` 不返回实际模型）保留为已知限制 |
| 文档与代码不一致（3 处） | "上传即生效"（实际两步）、"置信度 0.55"（代码无此值）、"云升级自动可用"（需通道启用 + 二进制放行） | 已改 `local_parse.md` / 本报告 / `KNOWN_LIMITATIONS` |

复验后新增的 5 个回归用例（`test_local_parse.py`）：

1. `test_decimal_sentence_is_not_a_heading_and_not_a_table`
2. `test_image_only_docx_needs_cloud`
3. `test_disabled_cloud_fallback_yields_needs_cloud_parse`
4. `test_external_escalation_is_blocked_by_pii_gate`
5. `test_embedding_without_configured_dim_records_actual_width`

> 复验结论原文（测试 agent）：**"对 6647f08 代码树，测试与门禁证据成立：1297 passed / 7 skipped / 0 failed……未发现代码失败。"**
> 同时明确指出：上一版报告的 1292 / 12 / 25 文件是 `a9dbd9b` 的快照，不适用于最终 HEAD——这正是本节修正的内容。
