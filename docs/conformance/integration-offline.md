# 集成效率审计：离线可用 vs 生产调用

- 审计日期：2026-12-05
- 仓库/后端：`E:\个人ai学习与成长系统项目\backend`
- 方式：**只读静态核对 + 本地离线探针**（不联网、不启服务、不改代码）
- 环境：Windows + `backend/.venv` Python 3.12.10、SQLAlchemy 2.0.58、SQLite(aiosqlite)；`pyBKT / py_irt / pyedmine / fsrs-optimizer / torch / pandas` **均未安装**
- 落盘：本文件之外未修改任何仓库文件；探针脚本全部写在 `%TEMP%\perf-offline\`（见 §8）
- 计数手段：`importlib.util.find_spec`/`import_module`/`Path.read_text` 猴补丁、`sys.addaudithook("open")`、SQLAlchemy `before_cursor_execute` 事件、计数版 `ConfigRegistry`/`PiiScrubber`+假网关

---

## 0. 结论表

| 能力 | 调用链（文件:行） | 次数 / 耗时（实测） | 评分 | 问题 |
|---|---|---|---|---|
| 评估后端懒加载（无外部库） | `app/modules/evaluation/runner.py:168-188` → `adapters.py:246-255` → `:172-188` → `:142-147` | 3 个可选后端一次 `run`：`find_spec` **6 次**、`import_module` **0 次**、`requirements-eval.txt` 读 **6 次**；run 总耗时 4.6–18.2 ms | 4/5 | 每个后端 `find_spec` ×2、文件读 ×2（异常提示与 skip 原因各构造一次）；`GET /baselines` 每次请求重扫（3 × find_spec + 6 × 文件读，2.2 ms）；`convert()/rows` 生产无人调用 = 死代码 |
| 评估后端「已安装」路径 | `adapters.py:246-255`（`load()` + `raise BackendNotReady`） | 假安装 pyBKT：`import_module` 1 次 → `BackendNotReady(reason=v1_interface_only)`；torch 未加载 | — | **接口未生效**（设计如此）：V1 只探测+转换，不训练不推理；三个 `predict` 全部落到 `BackendNotReady` |
| FSRS 隔离 | `offline/fsrs/*`（`app/**` 无引用） | `app/**` 223 个 .py **0 处** import `torch/fsrs/fsrs_optimizer/offline`（AST）；`alembic/migrations/scripts` 也是 0；`--check-isolation` 238 文件 **1276 ms** 通过 | 5/5 | 无 |
| FSRS `--dry-run` | `offline/fsrs/cli.py:262-335` → `pipeline.py:200-384` → `params.py:334-358` | **25.8 ms**；文件 IO：读 2 次（**同一输入 CSV 读两遍**）、写 2 次（params.json 10 701 B 原子写 + calibration.csv 273 B）；`torch/pandas/fsrs` 全程未进 `sys.modules` | 5/5 | 输入文件重复读（`detect_input_kind` + `load_attempts`）；10.7 KB 参数 JSON 每次都 `fsync` |
| taxonomy 导入（100 节点 + 99 边） | `knowledge/importers/taxonomy.py:1305-1323` → `:1202-1241` → `service.py:780-819` | 真实导入 **107 条 SQL / 107–140 ms**（104 SELECT + 2 INSERT + 1 UPDATE）；其中 **99 条是按主键逐节点 SELECT**（父链 N+1）；无 `parent_code` 时 **7 条 SQL / 46 ms** | 3/5 | 父节点解析 `_apply_parents` 逐节点 `session.get()`（`service.py:591`）= N+1，占全部 SQL 的 92%、耗时 ×2.5；分批只覆盖 INSERT |
| taxonomy dry-run | `service.py:797-819`（`atomic or dry_run` 同一路径 + `rollback`） | 与真实导入**同样的 107 条 SQL**（含 2 INSERT + 1 UPDATE），提交后回滚 → **落库 0 行** | — | 「零写」只是零**提交**，SQL 与写锁照样发生；预览不是只读 |
| taxonomy 幂等重跑 | `service.py:480-548` | 103 条 SELECT、**0 条写**、98.4 ms、行数不变（100/99） | — | 重跑仍要 103 条查询（含 99 条 by-PK） |
| 检索 search（SQLite，1000 chunks） | `ingestion/api.py:397-410` → `retrieval.py:151-206` → `:208-296` | 冷启动 **6 条 SQL / 59.7 ms**（5 SELECT + 1 INSERT）；4000 chunks 时 6 条 / 79.7 ms | 3/5 | 向量路只对**最新 50 条**做余弦（`LIMIT 50` 按 `created_at DESC`）——不是全表 O(N)，但**召回被腰斩**（正确性缺陷，不是性能问题） |
| 检索缓存命中 | `retrieval.py:221-249`（key 含 index_version）+ `:667-691` 校验 | 第二次同参 search：**4 条 SQL**（2 × `max(index_version)` + 1 次 space 校验 SELECT + 1 条指标 INSERT）/ 32.5–34.7 ms | 3/5 | 「缓存命中 0 SQL」**不成立**；每次 search 固定 2 条 `max()` 聚合 + 恒 1 条 INSERT |
| 检索指标写入 | `retrieval.py:760-786` | 每次调用 **+1 行** `retrieval_metrics`（实测 1 → 2 → 3） | 5/5 | 指标写在自己事务里、失败只告警（不污染读路径）——符合设计 |
| PII/外发（chat，4 条消息） | `tutor/llm_client.py:288-322` → `:740-763` → `:734-738` → `platform/pii.py:66-99`；网关前 `:316-320` → `platform/egress.py:69-129` | 1 次外发 = **1 次 `gateway.chat()`**，但 **4 次 `scrub()`**（每消息一次）+ **10 次 `config.get()`**：`llm` 3、`external_egress` 1、`pii_policy` **5**、`pricing` 1 | 3.5/5 | `pii_policy` 读 **N+1** 次（每条消息一次 `:736`，末尾断言又一次 `:756`）；`llm` 段一次调用读 3 次（`:670`、`:714→:665`、`:989`）；白名单 `allow_list` 每次线性扫描（`egress.py:134-142`） |
| PII/外发（embed，3 段文本） | `llm_client.py:491-522` | 1 次外发 = 3 次 `scrub()` + **7 次 `config.get()`**（`llm` 2、`external_egress` 1、`pii_policy` 3、`pricing` 1） | — | 同上的 N+1；`config.get` 每次 `deepcopy` 整个 section（无 IO，但纯 CPU 重复） |

评分口径：5 = 每次外发/每次运行的开销与代码结构都无可指摘；3 = 可用但存在 N+1 / 无效 IO / 语义缺陷；≤2 = 生产不可接受。

---

## 1. 评估后端：懒加载与「接口未生效」

### 1.1 代码事实（人读级）

- `_module_available()`（`adapters.py:142-147`）= 唯一探测点，只调 `importlib.util.find_spec`，异常一律吞掉当「不可用」。
- `load()`（`adapters.py:172-188`）：先 `is_available()`（**又一次** `find_spec`），再 `import_module`；两条失败路径都抛 `OptionalDependencyMissing`，且**都调用 `installation_hint()`**。
- `installation_hint()` → `requirement_line()` → `requirements_lines()` 每次 `REQUIREMENTS_FILE.read_text()`（`adapters.py:99-112`，**无缓存**）。
- `predict()`（`adapters.py:246-255`）：先 `self.load()`，**无条件** `raise BackendNotReady(reason="v1_interface_only")`——不训练、不推理。
- runner 侧：`_evaluate_model()`（`runner.py:168-188`）对非本地模型只调 **1 次** `predict()`；捕获 `OptionalDependencyMissing/BackendNotReady` 后 `return ModelResult(status="skipped")`，**不会**再进 `_score()`，因此**不存在重复加载/重复预测**。
- `missing_backend_reason()`（`adapters.py:335-348`）再 `find_spec` 一次 + `installation_hint()` 再读一次文件 —— 这就是每个缺失后端的 ×2。
- `convert()`（`adapters.py:191-236`）与三个 `_rows()`：**只在 `tests/modules/test_evaluation.py:578-592` 被调用**，任何运行路径都不调用。

### 1.2 实测（120 条 inline 记录，bootstrap=50）

| 场景 | find_spec | import_module | requirements-eval.txt 读取 | run 耗时 | 结果 |
|---|---|---|---|---|---|
| 仅本地基线（rule_beta+majority） | 0 | 0 | 0 | 18.2 ms（含首次预热） | 2 × ok |
| + pybkt | 2（`pyBKT` ×2） | 0 | 2 | 10.5 ms | pybkt=skipped |
| + 3 个可选后端 | 6 | 0 | 6 | 4.6 ms | 3 × skipped |
| `GET /baselines` → `describe_backends()` | 3 | 0 | 6 | 2.2 ms | available=False ×3 |
| 假安装 pyBKT 后 `predict()` | —（已替换探测器） | 1（`pyBKT`） | 0 | — | `BackendNotReady: …reason=v1_interface_only`；`torch` 未加载 |

**判定**：懒加载成立——导入期零 `find_spec`，只有显式选到该模型才探测；未安装时 **skip 不崩**（报告里带安装提示）；一次 `run` 不重复加载、不重复转换；`PyEdmine/pyBKT/py-irt` 的 `predict` **仍是 `BackendNotReady`，V1 接口未生效**（符合 CONTRACTS §6 的诚实边界，不是缺陷）。

### 1.3 问题

1. **P2** 每个缺失后端一次 run 读 2 次 `requirements-eval.txt`、`find_spec` 2 次；3 个后端就是 6 次文件读。文件仅 2.8 KB，影响小，但 `describe_backends()` 是 **HTTP 每次请求重算**（`api.py:81-85`），可缓存（模块级 `functools.lru_cache` 或启动期快照）。
2. **P2** `convert()/rows` 是死代码（生产 0 调用）——要么接进 run 报告（`rows` 写进 notes），要么标注「仅测试」，避免验收时被当作已生效能力。
3. **P3** skip 原因靠异常信息字符串拼装（`runner.py:173-184`），同一个原因被构造两次（`OptionalDependencyMissing` 的 hint + `missing_backend_reason()`）。

---

## 2. FSRS：`app/**` 零引用、dry-run 的 IO 与耗时

### 2.1 隔离（AST + 官方自检）

| 检查 | 结果 |
|---|---|
| `app/**/*.py`（223 个文件）import `torch/fsrs/fsrs_optimizer/offline` | **0 处**（AST 遍历 `Import`/`ImportFrom`，模块级与函数级都算） |
| `alembic/` 6 个、`migrations/` 1 个、`scripts/` 8 个 .py | **0 处** |
| `python -m offline.fsrs.cli --check-isolation` | 通过；238 文件、**1276 ms**；并核对 `pyproject/uv.lock`、`Dockerfile`、`.dockerignore`、`requirements-offline.txt` |
| 进程内 `sys.modules` | `--dry-run` 前后均无 `torch` / `fsrs` / `fsrs_optimizer` / `pandas` |

### 2.2 `--dry-run` 一次（400 条 attempt / 20 张卡 / 29 088 B CSV）

- 耗时 **25.8 ms**，退出码 0，`guardrails.dry_run=true`、`writes_database=false`。
- `open()` 审计事件 **6 个**：

| 类别 | 次数 | 说明 |
|---|---|---|
| 读输入 CSV | **2** | `detect_input_kind()`（`dataset.py:309`）读一遍，`load_attempts()`（`dataset.py:216`）再读一遍 |
| 写参数 JSON | 1（临时文件）+ `os.replace` | `params.py:334-358` 原子写，含 `flush`+`fsync`，产物 10 701 B |
| 写校准 CSV | 1 | `pipeline.py:370-373`，273 B |
| 非数据文件 | 2 | 解释器 `locale.pyc`、`out/` 目录本身的一次 open（目录创建/tempfile 路径，非数据读写） |

**判定**：离线可用、隔离干净、dry-run 无需 torch/fsrs；产物不落源码树（默认 `%TEMP%\fsrs-poc-out`）。唯一可优化项是**输入文件读两遍**（`--input` 场景 2 次 `open`，大 CSV 时是实打实的双倍 IO + 双倍解析），可让 `detect_input_kind` 复用已读 header/text。

---

## 3. taxonomy 导入：SQL 次数、N+1、dry-run

fixture：**100 节点 + 99 条 prerequisite 边**（单 stage、单 graph_version、`parent_code` 二叉堆结构，21 249 B JSON）。

| 场景 | SQL 总数 | 明细 | 耗时 | 落库行数 |
|---|---|---|---|---|
| dry_run=True（chunk 500） | **107** | SELECT 104、INSERT 2、UPDATE 1 | 140.3 ms | **0 / 0**（回滚） |
| dry_run=False（chunk 500） | **107** | SELECT 104、INSERT 2、UPDATE 1 | 107.1 ms | 100 / 99 |
| 同版本重跑（幂等） | **103** | SELECT 103、写 0 | 98.4 ms | 100 / 99（不变） |
| chunk_size=25、atomic=False | 122 | SELECT 113、INSERT 8、UPDATE 1 | 178.2 ms | 100 / 99 |
| 同 fixture 但 **全部无 `parent_code`** | **7** | SELECT 5、INSERT 2 | **46.1 ms** | 100 / 99 |

### 3.1 结论

- **分批存在，但只覆盖 INSERT**：节点/边按 `chunk_size` 切块（`service.py:787-814`、`:726-739`），500 条一批 → 100 节点 1 条 `INSERT`；`chunk_size=25` 时 4 条节点 INSERT + 4 条边 INSERT，跨块父节点多出 4 次 `_lookup_nodes`（`service.py:486`）。这是正确做法。
- **N+1 在父链**：`parent_code` 存在时多出 **99 条按主键 SELECT**（`SELECT knowledge_nodes.id AS knowledge_nodes_id, …`），来自 `_apply_parents` 里的 `child = await session.get(KnowledgeNode, child_id)`（**`service.py:591`**，逐节点调用，无批量、无 identity-map 命中）。对照组（无 parent）证明这 99 条与节点数 1:1：SQL 107 → 7、耗时 116 → 46 ms（约 **2.5×**）。
- **dry-run 不是零 SQL**：`write_graph` 中 `if atomic or dry_run:` 走**完全相同的写入路径**，最后 `session.rollback()`（`service.py:797-819`）。所以 dry-run 依旧执行 2 条 INSERT + 1 条 UPDATE、依旧持有写事务；「零写」只是零提交（行数 0）。预览大文件时对生产库仍有写锁与 WAL 压力。
- **幂等**：重跑 0 写，符合文档；但 103 条查询里 99 条仍是 by-PK 载入。

### 3.2 问题

1. **P1** 父链 N+1（`service.py:591`）——100 节点代价可忽略，10 万节点 × 每节点一次 SELECT 会直接拖垮导入；已有 `id_map` 却仍走 `session.get()` 回库（应直接用 `id_map`/`parent_id` 批量 UPDATE，或先批量取父行再内存挂接）。
2. **P2** dry-run 复用写路径（文档已声明「同一算法」），但对外文案是「零写」；建议在报告/README 明确「零提交、非零 SQL」，或为 dry-run 提供 read-only 预演模式。

---

## 4. 检索：SQL 次数、LIMIT 下推、缓存、指标

### 4.1 实测（SQLite，dim=64，全部 chunk 带 embedding，`query_embedding` 走 `filters.extra` 以免调 LLM）

| 场景 | SQL | 明细 | 耗时 | Python 余弦次数 | 返回 | 指标行 |
|---|---|---|---|---|---|---|
| 1000 chunks 冷启动 | **6** | 2 × `max(index_version)`、1 × `has_embeddings`、1 × keyword LIKE、1 × vector JSONB、1 × 指标 INSERT | 59.7 ms | **50** | 20 | 1 |
| 1000 chunks 第二次同参 | **4** | 2 × `max(index_version)` + 1 × `id IN (…)` space 校验 + 1 × 指标 INSERT | 32.5 ms | **0** | 20（cached=True） | 2 |
| 4000 chunks 冷启动 / 缓存 | 6 / 4 | 同上 | 79.7 / 34.7 ms | 50 / 0 | 20 | — |
| 纯 Python 余弦全表估算（1000 行 × 64 维） | — | — | **7.6 ms** | 1000 | — | — |

### 4.2 判定

- **候选有 `LIMIT` 下推，不是全表取回**：向量路 `… WHERE embedding IS NOT NULL … ORDER BY created_at DESC, id LIMIT vector_limit(50)`（`retrieval.py:443-451`），余弦只算 50 次，与 N 无关（1000 与 4000 chunks 均 50 次）。所以「全表取回再 Python 余弦 → O(N)」**不成立**。
- 但这是**用召回换性能**：`ORDER BY created_at DESC` 先截断 50 条，再按余弦排序 —— 只有**最新的 50 个 chunk** 能进向量路，历史 chunk 在 SQLite/JSONB 路径下**永远检索不到**。这属于功能缺陷（P0 级正确性），比 O(N) 更值得修：正确写法是先按余弦（或候选池）排序再 LIMIT，或先取更多候选（如 `vector_limit × 20`）仍限制在可接受的上界。
- 关键词路同病：`content LIKE … OR lower(title) LIKE … ORDER BY created_at DESC LIMIT 50`（`retrieval.py:312-337`），无相关度排序，同样是「越新越优先」。
- 若将来真做全表 Python 余弦：1000×64 维 ≈ 7.6 ms，看起来能接受，但它是 **O(N·d)**；1024 维 × 10 万 chunk 会到秒级，必须走 pgvector（`retrieval.py:977-999`，PG 分支已有 `<=> + LIMIT`）。
- **缓存命中不是 0 SQL**：即使命中也要 2 条 `max(index_version)`（`repository.current_index_version`，`repository.py:143-159`）+ 1 条 `id IN (…)` space 复核（`retrieval.py:667-691`）+ 1 条指标 INSERT。若要「命中≈0」，需给 `index_version` 加内存版本号或把复核结果按 key 缓存。
- **指标写入每次 1 行**，且写在搜索事务之外（`retrieval.py:196-205`、`:760-786`），失败不抛 —— 设计正确。注意每次 search 至少 2 条聚合 + 1 条 INSERT，等于「读 1 次赠送 3 次 IO」。

---

## 5. PII / Egress：一次外发到底扫几次、读几次配置

真实类、假网关（`gateway.chat` 直接返回 `LLMResponse`，`db=None` 使记账空转），计数版 `ConfigRegistry` 与 `RegexPiiScrubber`：

| 场景 | 外发次数 | `scrub()` 次数 | `config.get()` 次数 | 分布 |
|---|---|---|---|---|
| `chat()`，4 条消息（含姓名/手机/邮箱） | 1（`gateway.chat` 1 次） | **4** | **10** | `llm` 3、`external_egress` 1、`pii_policy` **5**、`pricing` 1 |
| `embed()`，3 段文本 | 1 | **3** | **7** | `llm` 2、`external_egress` 1、`pii_policy` 3、`pricing` 1 |

- 代码对应：`_scrub_messages`（`llm_client.py:740-763`）逐条消息调 `_scrub_text`（`:734-738`），**每条消息都重读一次 `pii_policy`**（`:736`），循环结束再读一次（`:756`）→ **N+1**。
- `llm` 段一次 `chat` 读 3 次：`_space_model_config` 读 1 次（`:670`）、`_prompt_version` 再读 1 次（`:714` → `:665`）、`_note_latency` 读 1 次（`:989`）。
- 白名单每次外发只读 1 次 `external_egress`（`egress.py:56-66`，经 `policy.assert_allowed` → `section()`），但 `_entry()` 对 `allow_list` **线性扫描**（`egress.py:132-142`），4 通道 × 多次调用可忽略，通道数增长后建议建字典。
- `ConfigRegistry.get()` 每次都 `deepcopy` 整段（`registry.py:104-117`，持 `RLock`）——**没有 IO**，所以「重复读白名单/配置」的代价是 CPU + 锁竞争，不是磁盘/DB；但在每消息路径上放大到 N+1 属可避免的浪费。
- 结论：**一次外发的 scrub 次数 = 消息条数（chat）/ 文本条数（embed），不是 1**；「一次外发 1 次脱敏」只有把整包 payload 一次性 scrub 才成立（现实现是逐条消息，语义上更细粒度，但配置读取应提到循环外一次）。
- 代码观察（未实测）：`RegexPiiScrubber.flush()` 对每条待落库映射先做一次存在性 SELECT（`platform/pii.py:126-136`），同样是 N+1；调用点在 `/pii/scrub` 路由与工具调用收尾。

---

## 6. 离线可用 vs 生产调用

| 能力 | 离线可用？ | 生产调用？（入口 / 是否真生效） |
|---|---|---|
| 评估 `run`（含可选后端） | ✅ CLI `python -m app.modules.evaluation.cli`、`POST /api/v1/evaluation/run`（admin，同步返回，不落库不发外部请求） | ⚠️ 仅 admin 离线接口；三个可选后端 `predict` **恒抛 `BackendNotReady`（v1_interface_only）** → 生产**不生效**，报告里恒为 `skipped` |
| 评估 `GET /baselines` | ✅ | ✅ 生产只读接口；每次请求 3 × `find_spec` + 6 次文件读（2.2 ms），可接受但可缓存 |
| FSRS PoC | ✅ 仅离线（`python -m offline.fsrs.cli`，`--dry-run` 25.8 ms；`--check-isolation` 1.28 s） | ❌ 生产**不可用**：`app/**` 0 import（AST 证实）、依赖不入 `pyproject/Dockerfile`、`.dockerignore` 排除 `offline/` |
| taxonomy 导入 | ✅ CLI `scripts/import_taxonomy.py` / `import_taxonomy()` | ✅ 生产可用（后台导入/运维 CLI），但父链 N+1 + dry-run 仍执行写 SQL |
| 检索 search | ✅（SQLite 可跑，6 条 SQL） | ✅ 生产热路径 `POST /api/v1/ingestion/retrieval/search`（`ingestion/api.py:397`）；服务在 `app.state` 单例（`:79-94`），LRU 跨请求有效；但 SQLite/JSONB 下向量召回只有最新 50 条 |
| PII/Egress | ✅ 可单测（假网关 + 保守 scrubber 兜底） | ✅ 生产热路径：`chat()/embed()` 每次外发先 `assert_allowed`（`llm_client.py:316-320`）再逐条 `scrub`；`doc_parse` 走 `pipeline.py:1155` 的同款闸门 |

---

## 7. 问题与优先级

| 级别 | 问题 | 位置 | 影响 | 建议 |
|---|---|---|---|---|
| **P0** | SQLite/JSONB 向量路先 `ORDER BY created_at DESC LIMIT 50` 再余弦 → 只对最新 50 条排序 | `retrieval.py:443-459` | 历史 chunk **永远检索不到**，混合检索的向量分量为假 | 先取更大候选池再排序，或按 pgvector 分支语义对齐；至少把 `vector_limit` 与「候选截断」分离 |
| **P1** | 父链逐节点 `session.get()` | `service.py:591`（`_apply_parents`） | 100 节点 +99 SQL、+2.5× 耗时；万级节点不可用 | 用 `id_map` + 内存 `parent_id` 映射，批量 UPDATE |
| **P2** | 缓存命中仍 4 条 SQL，含 2 条 `max(index_version)` | `retrieval.py:221`、`repository.py:151-158` | 命中路径仍打 3 次读库 + 1 次写 | `index_version` 进内存（写路径递增）或缓存到秒级 |
| **P2** | 每消息重读 `pii_policy`（N+1），`llm` 段一次调用读 3 次 | `llm_client.py:736`、`:756`、`:670`、`:714`、`:989` | 纯 CPU `deepcopy` + 全局 RLock，消息越多越贵 | 循环前读一次，函数间传 `policy` |
| **P2** | 每个缺失后端 `find_spec` ×2、`requirements-eval.txt` 读 ×2；`GET /baselines` 每请求重算 | `adapters.py:99-112`、`:172-188`、`:335-348`；`api.py:81-85` | 毫秒级，但属无效 IO | `requirements_lines()` 加缓存；`describe_backends()` 缓存 |
| **P2** | dry-run 复用写路径（执行 INSERT/UPDATE 后回滚） | `service.py:797-819` | 「零写」文案与实际 SQL 不符；大文件预览占写事务 | 明确文案或加只读预演分支 |
| **P3** | 输入 CSV 被读两遍 | `dataset.py:309` + `:216` | 大 CSV 双倍解析 IO | 复用首次读取的文本/header |
| **P3** | `convert()/rows` 死代码；`flush()` 存在性查询 N+1 | `adapters.py:191-236`；`platform/pii.py:126-136` | 维护误导 / 映射多时放大 | 标注仅测试；flush 改批量查询 |

---

## 8. 复现方法与临时脚本要点

所有探针脚本在 `%TEMP%\perf-offline\`（**未写入仓库**），统一用 `backend\.venv\Scripts\python.exe` 运行，工作目录 `backend`：

```powershell
cd E:\个人ai学习与成长系统项目\backend
.\.venv\Scripts\python.exe C:\Users\XFGF\AppData\Local\Temp\perf-offline\probe_eval.py
.\.venv\Scripts\python.exe C:\Users\XFGF\AppData\Local\Temp\perf-offline\probe_fsrs2.py
.\.venv\Scripts\python.exe C:\Users\XFGF\AppData\Local\Temp\perf-offline\probe_taxonomy.py
.\.venv\Scripts\python.exe C:\Users\XFGF\AppData\Local\Temp\perf-offline\probe_retrieval.py
.\.venv\Scripts\python.exe C:\Users\XFGF\AppData\Local\Temp\perf-offline\probe_pii.py
.\.venv\Scripts\python.exe C:\Users\XFGF\AppData\Local\Temp\perf-offline\ast_check.py
.\.venv\Scripts\python.exe -m offline.fsrs.cli --check-isolation
```

要点（照抄即可复现）：

1. **评估**（`probe_eval.py`）：先 `importlib.util.find_spec = 包装器`、`importlib.import_module = 包装器`、`Path.read_text = 包装器`，再 `sys.path.insert(0, str(backend))` 并 import runner；`EvaluationRequest(dataset_source=INLINE, records=120 条合成行, models=(...))`；每轮 `reset()` 后计时；「已安装」路径用 `sys.modules["pyBKT"] = types.ModuleType("pyBKT")` + 假 `find_spec` 模拟。
2. **FSRS**（`probe_fsrs2.py`）：`sys.addaudithook(lambda e,a: records.append(a) if e=="open" and active else None)`；生成 400 行 attempt CSV（列见 `dataset.ATTEMPT_REQUIRED_COLUMNS`）；`main(["--input",csv,"--out",out,"--dry-run","--quiet"])`；结束检查 `sys.modules` 里有无 `torch/pandas/fsrs`。
3. **taxonomy**（`probe_taxonomy.py`）：`Database("sqlite+aiosqlite:///…")` + `create_all()`；`event.listen(db.engine.sync_engine, "before_cursor_execute", cb)` 收集语句；100 节点二叉父结构 + 99 边；分别跑 `dry_run=True/False`、重跑、`chunk_size=25, atomic=False`；用 `select(func.count())` 验证落库行数。对照实验：把 `parent_code` 全置 `None`（7 条 SQL）即可证明 99 条 by-PK 查询来自父链。
4. **检索**（`probe_retrieval.py`）：建 1000/4000 个 `KnowledgeChunk`（`embedding` 64 维随机、`index_version=3`）+ 1 个 `SourceDocument`；`HybridRetrievalService(db, ConfigRegistry())`；`RetrievalFilters(extra={"query_embedding": [...]})` 避免调 LLM；用 `before_cursor_execute` 计数 + 猴补 `retrieval._cosine` 计调用次数；同参再跑一次看缓存（`result.cached` / `routes.status=="cache_hit"`）。
5. **PII/Egress**（`probe_pii.py`）：`CountingConfig(ConfigRegistry)` 记录 `get(section)`；`CountingScrubber(RegexPiiScrubber)` 计 `scrub()`；假网关实现 `chat/embed` 返回 `LLMResponse/EmbeddingResult`；`bind_egress_policy(config, ConfigEgressPolicy(config))` 后 `SqlLLMClient(..., db=None, gateway=fake)`，避免 DB 与网络。
6. **AST 检查**（`ast_check.py`）：遍历 `app/`、`alembic/`、`migrations/`、`scripts/` 的 `Import`/`ImportFrom`（`node.level == 0`），命中 `torch/fsrs/fsrs_optimizer/offline*` 即报。

注意事项：
- SQLite 与 PG 的路径不同——本审计的 6/4 条 SQL、50 次余弦都来自 **SQLite + JSONB 回退分支**；PG 分支（`retrieval.py:977-1019`）为 `<=> + LIMIT`，未在本环境验证。
- 本机无 `pyBKT/py_irt/pyedmine/fsrs/torch`，「已安装」结论由假模块 + 假 `find_spec` 模拟得出（只证明控制流，不证明真实库能跑）。
- 计时为单机冷/热混合样本（Windows + `%TEMP%`），绝对值请以相对量级看待（如 107 vs 7 条 SQL、59.7 vs 79.7 ms）。