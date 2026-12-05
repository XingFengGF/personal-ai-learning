# cn-math-taxonomy 导入器集成审计（只读）

- 审计对象：`app.modules.knowledge.importers`（CLI + taxonomy 解析/写入）与 `app.modules.knowledge` 图谱读取服务
- 工作目录：`E:\个人ai学习与成长系统项目\backend`
- 执行方式：`uv run`，临时 SQLite 库 `_audit_tax.db`
- 约束：不改代码、不联网、不部署；唯一写入文件为本报告
- 结论：**“导入后图谱服务能读到”成立；“走同一写库路径”只在 Database/ORM/表结构这一层成立，并不经过 `SqlKnowledgeStore`，且存在并行第二套导入实现与 graph_version 版本隔离缺陷。**

---

## 1. 结论摘要

| 验证项 | 结果 | 说明 |
| --- | --- | --- |
| CLI 可独立运行 | ✅ | `--help` 正常，参数齐全 |
| 导入确实落库 | ✅ | 12 节点 / 12 边，`knowledge_nodes`、`knowledge_edges` 各 12 行 |
| 重复导入幂等 | ✅（行级） | 第二次 `created=0 updated=12`，边 `created=0 skipped=12`，总行数仍为 12/12 |
| 图谱服务能读到 | ✅ | 通过 `KnowledgeGraphService` 拿到 n05 的 3 个前置节点，能反查 code/name |
| 复用同一 ORM/store | ⚠️ 部分成立 | 复用 `Database.session()` 与 `KnowledgeNode/KnowledgeEdge` ORM；**未复用 `SqlKnowledgeStore`**，store 中另有 `import_graph()` 平行实现 |
| 无私有 SQL 写路径 | ✅ | `importers/*.py` 中无 `INSERT INTO`、无 SQLAlchemy `text()`；grep 命中均为 `read_text()`/`_optional_text()` 等误报 |
| 单元测试 | ✅ | `27 passed in 15.59s` |
| graph_version 版本语义 | ❌ | 版本不是幂等键；换版本重导会原地覆盖节点，且节点/边版本会分叉（见 5.2） |

---

## 2. 调用链（带行号）

### 2.1 写入链路（CLI 实际路径）

```
app/modules/knowledge/importers/cli.py:213  main()
  └─ cli.py:189            settings = Settings()
     cli.py:190            database_url = args.database_url or settings.database_url
     cli.py:191            database = Database(database_url)          # CLI 自建，不经模块生命周期
     cli.py:194-208        return await import_taxonomy(...)         # 显式传入 db / dry_run / graph_version ...
        └─ taxonomy.py:1450  async def import_taxonomy(db: Database, ...)
             taxonomy.py:1504-1506  document_from_text / load_document
             taxonomy.py:1511  graph = prepare_graph(...)            # 解析、映射、校验、环检测
             taxonomy.py:1336   async def _write(db, graph, ...)
                taxonomy.py:1351  async with db.session() as session:          # 原子模式
                   ├─ taxonomy.py:1152  _upsert_node_chunk()
                   │     taxonomy.py:1156  _lookup_nodes()  → select(KnowledgeNode) 1137-1143
                   │     taxonomy.py:1161  KnowledgeNode(...) / 1173 session.add(row)
                   │     taxonomy.py:1184  row.graph_version = node.graph_version ...
                   │     taxonomy.py:1187  await session.flush()
                   ├─ taxonomy.py:1199  _apply_parents()
                   │     taxonomy.py:1238  child.parent_id = parent_id
                   └─ taxonomy.py:1298  _upsert_edge_chunk()
                         taxonomy.py:1274  _existing_edges() → select(KnowledgeEdge) 1281-1288
                         taxonomy.py:1320  KnowledgeEdge(...) 1321 / 1332 flush
```

`PreparedNode.key` 的定义（决定幂等键）：

```
taxonomy.py:225-226
    @property
    def key(self) -> tuple[str, str]:
        return (self.stage_tag, self.code)
```

### 2.2 读取链路（图谱服务）

```
app/modules/knowledge/module.py:30-33      startup(): SqlKnowledgeGraphService(ctx.db) → register_service(KnowledgeGraphService, graph)
服务注册表：app/kernel/context.py:49       ServiceRegistry.get(proto, *, requester)
读取实现：app/modules/knowledge/service.py:153  class SqlKnowledgeGraphService(KnowledgeGraphService)
  └─ service.py:286  async def prerequisite_ids(ctx, node_id, *, max_depth=3)
       service.py:307  async with self._db.session() as session:
       service.py:308  row = await session.get(KnowledgeNode, node_id)
       service.py:324-336  select(KnowledgeEdge.from_node_id, .to_node_id).where(
                             to_node_id.in_(frontier), relation_type == "prerequisite")
```

即：**写端与读端共用同一个 `Database` 引擎、同一组 `KnowledgeNode/KnowledgeEdge` ORM 模型和同一张表**，因此导入后可被服务读取；但写端绕过了 `SqlKnowledgeStore` 的封装。`SqlKnowledgeStore.import_graph()`（`service.py:863`）是 HTTP 侧的另一套导入实现。

---

## 3. 命令与输出（按执行顺序）

### 3.1 CLI 帮助

```bash
$ uv run python -m app.modules.knowledge.importers.cli --help
usage: python -m app.modules.knowledge.importers.cli [-h] --path PATH
                                                     [--format {auto,json,jsonl,csv}]
                                                     [--mapping MAPPING]
                                                     [--dry-run]
                                                     [--stage-tag STAGE]
                                                     [--subject SUBJECT]
                                                     [--graph-version VERSION]
                                                     [--source-ref REF]
                                                     [--license-ref REF]
                                                     [--chunk-size N]
                                                     [--commit-every N]
                                                     [--database-url URL]
                                                     [--json] [--quiet]

把外部知识图谱（cn-math-taxonomy 等）导入 knowledge_nodes /
knowledge_edges。上游数据需自行获取并核对许可证，本仓库不内置。
...
  --graph-version VERSION   图谱版本，写入每一行（8.4 规则 3）
  --source-ref REF          来源标识，如 cn-math-taxonomy@v2025.01.01（8.4 规则 3）
  --database-url URL        覆盖 settings.database_url（默认读环境/配置）
```

### 3.2 建临时库

```bash
$ export APP_DATABASE_URL='sqlite+aiosqlite:///./_audit_tax.db'
$ uv run python -c "import asyncio; from app.kernel.config.settings import Settings; from app.kernel.db.database import Database; from app.main import create_app; app=create_app(); asyncio.run(app.state.db.create_all())"
[exit=0]
$ ls -la _audit_tax.db
-rw-r--r-- ... 843776 Dec  4 22:00 _audit_tax.db
```

建表脚本实际使用了 `create_app()` 的默认 `Settings`/`Database`，与 CLI 的 `--database-url` 指向同一文件；`create_all()` 建出 44 张表，含 `knowledge_nodes`、`knowledge_edges`。

### 3.3 dry-run（不写库）

```bash
$ uv run python -m app.modules.knowledge.importers.cli --path tests/fixtures/taxonomy_sample.json \
    --database-url sqlite+aiosqlite:///./_audit_tax.db --stage-tag middle --subject math \
    --source-ref fixture-audit --graph-version audit-1 --dry-run
taxonomy import dry-run（未写库）
  format=json source=tests\fixtures\taxonomy_sample.json
  nodes: created=12 updated=0 total=12
  edges: created=12 skipped=0 ignored=0 total=12
  stage_tag=middle subject=math cycles=0
  graph_version=audit-1 source_ref=fixture-audit license_ref=fixture-only: hand-written sample, not upstream data
  warnings=0
提示：--dry-run 只统计，数据库没有任何写入。
[exit=0]
```

### 3.4 首次真导入

```bash
$ uv run python -m app.modules.knowledge.importers.cli --path tests/fixtures/taxonomy_sample.json \
    --database-url sqlite+aiosqlite:///./_audit_tax.db --stage-tag middle --subject math \
    --source-ref fixture-audit --graph-version audit-1
  · nodes 12/12 (created=12, updated=0)
  · edges 12/12 (created=12, skipped=0)
taxonomy import 导入完成
  format=json source=tests\fixtures\taxonomy_sample.json
  nodes: created=12 updated=0 total=12
  edges: created=12 skipped=0 ignored=0 total=12
  stage_tag=middle subject=math cycles=0
  graph_version=audit-1 source_ref=fixture-audit license_ref=fixture-only: hand-written sample, not upstream data
  warnings=0
[exit=0]
```

落库核对：

```
tables 含 knowledge_nodes / knowledge_edges
knowledge_nodes total= 12
knowledge_edges total= 12
nodes by graph_version: [('audit-1', 12)]
edges by graph_version: [('audit-1', 12)]
node cols: id, stage_tag, subject, code, name, description, parent_id, source_ref,
           license_ref, graph_version, ordinal, metadata, created_at, updated_at, schema_version
parent_id 非空行数 = 2   # n04、n05 的 parent 指向 n03（fixture 中 n03=一元一次方程）
```

> 说明：首轮直接 `python` 读 SQLite 时中文显示为乱码（``），是 Windows 控制台输出编码所致；随后以 `PYTHONIOENCODING=utf-8` 通过服务层读回时中文正常（见 3.6），数据本身无编码问题。

### 3.5 二次导入（幂等验证）

```bash
$ （同上命令，去掉 --dry-run 的重复执行）
  · nodes 12/12 (created=0, updated=12)
  · edges 12/12 (created=0, skipped=12)
taxonomy import 导入完成
  format=json source=tests\fixtures\taxonomy_sample.json
  nodes: created=0 updated=12 total=12
  edges: created=0 skipped=12 ignored=0 total=12
  stage_tag=middle subject=math cycles=0
  graph_version=audit-1 source_ref=fixture-audit license_ref=fixture-only: hand-written sample, not upstream data
  warnings=0
[exit=0]
```

**幂等证据**：`created=0`，节点总数仍为 12、边总数仍为 12（无重复行）；更新计数为 12 说明走的是 upsert 更新而非插入。

### 3.6 图谱服务查询（服务层读回）

脚本：`create_app()` → `async with app.router.lifespan_context(app)` 触发模块注册 → `app.state.services.get(KnowledgeGraphService, requester='audit')`；`RequestContext(user_id=None, space_id=None, role='audit', ...)` 下 `space_id=None` 不做空间过滤（`service.py:160-164`）。

```
service impl: app.modules.knowledge.service.SqlKnowledgeGraphService
nodes in db (audit-1): 12
codes: ['fixture.math.n01', ..., 'fixture.math.n12']
query node: fixture.math.n05 61cb0424-8749-44c3-8dfc-1e48567c7fef stage= middle subject= math
prerequisite_ids count: 3
prerequisite_ids raw: ['b6af9cb0-5ebb-4fc9-a6c5-6534d49a352f',
                       '446f66f9-af5e-43fb-a9eb-2e2ce945da77',
                       '8ac78f1f-b944-4019-b747-2fdc6550f248']
prerequisite codes: [('fixture.math.n03', '一元一次方程（fixture）', 'None'),
                     ('fixture.math.n01', '有理数基础（fixture）', 'None'),
                     ('fixture.math.n02', '整式运算（fixture）', 'None')]
get_node first: fixture.math.n01 有理数基础（fixture） middle math None
[exit=0]
```

结论：通过公开契约 `KnowledgeGraphService.prerequisite_ids()` 能按 `graph_version=audit-1` 的节点 code 查到导入的前置边（n05 ← n03、n01、n02，与 fixture 中 `n01→n03`、`n02→n03`、`n03→n05` 一致），`get_node()` 也能读回中文名/学段/学科。

### 3.7 grep：写库实现证据

```bash
$ grep -n "SqlKnowledgeStore\|session\|select(" app/modules/knowledge/importers/taxonomy.py | head -20
1128:    session: AsyncSession,
1137:        await session.scalars(
1138:            select(KnowledgeNode).where(
1152:    session: AsyncSession,
1156:    existing = await _lookup_nodes(session, (node.key for node in chunk))
1173:            session.add(row)
1187:    await session.flush()
1199:    session: AsyncSession,
1210:        extra = await _lookup_nodes(session, missing)
1236:    child = await session.get(KnowledgeNode, child_id)
1239:    await session.flush()
1253:    session: AsyncSession,
1265:        rows = await _lookup_nodes(session, unknown)
1274:    session: AsyncSession,
1282:        await session.scalars(
1283:            select(KnowledgeEdge).where(
1298:    session: AsyncSession,
1304:    await _resolve_edge_nodes(session, chunk, id_map)
1310:    existing = await _existing_edges(session, triples)
1320:        session.add(
```

说明：`taxonomy.py` 中 **没有出现 `SqlKnowledgeStore`**，而是直接 `db.session()` + `select()/session.add()` 操作 ORM；这是“同一 ORM/表/引擎”，不是“同一 store 封装”。

```bash
$ grep -n "INSERT INTO\|text(" app/modules/knowledge/importers/*.py
mapping.py:198:        return json.loads(path.read_text(encoding="utf-8"))
taxonomy.py:350:        text = Path(path).read_text(encoding="utf-8-sig")
taxonomy.py:490:def document_from_text(
taxonomy.py:533:        document = document_from_text(text, fmt=fmt, source="<stdin>")
taxonomy.py:543:        text = file_path.read_text(encoding="utf-8-sig")
taxonomy.py:551:    document = document_from_text(
taxonomy.py:582:def _text(value: Any, *, what: str, limit: int) -> str:
...（其余均为 _optional_text / 变量名）
[grep-exit=0]
```

结论：**无 `INSERT INTO`，无 SQLAlchemy `text()` 原始 SQL**。命中的全部是 `Path.read_text()`、`document_from_text()`、`_optional_text()` 等字符串/文件处理，属误报。写入一律走 ORM。

### 3.8 单元测试

```bash
$ uv run pytest tests/modules/test_taxonomy_import.py -q
...........................                                              [100%]
27 passed in 15.59s
[pytest-exit=0]
```

### 3.9 清理

```bash
$ rm -f _audit_tax.db _audit_tax.db-wal _audit_tax.db-shm
$ ls _audit_tax.db*
ls: cannot access '_audit_tax.db*': No such file or directory
```

### 3.10 补充实验：换 `graph_version` 重导（问题 5.2 的证据）

在服务查询完成后、删库前执行：

```bash
$ ... --graph-version audit-2   # 同一 fixture、同一库
  · nodes 12/12 (created=0, updated=12)
  · edges 12/12 (created=0, skipped=12)
  nodes: created=0 updated=12 total=12
  edges: created=0 skipped=12 ignored=0 total=12
  graph_version=audit-2 ...

SQLite 核对：
nodes: [('audit-2', 12)]     # 12 个节点全部被改写为 audit-2，audit-1 消失
edges: [('audit-1', 12)]     # 边仍是 audit-1
total nodes: 12
```

---

## 4. 幂等与一致性证据

1. 行数不变：两次导入后 `knowledge_nodes=12`、`knowledge_edges=12`。
2. 计数正确：第二次 `created=0/updated=12`（节点）、`created=0/skipped=12`（边）。
3. 幂等键：节点为 `(stage_tag, code)`（`PreparedNode.key`，taxonomy.py:225-226；`_lookup_nodes` taxonomy.py:1137-1147），边为 `(from_node_id, to_node_id, relation_type)`（`_existing_edges` taxonomy.py:1274-1296）。
4. 一致性限制：上述键都**不含** `graph_version`；边键还不含 `weight/source_ref`。因此“幂等”只保证行不重复，不保证版本可追溯、权重可更新（见 5.2、5.3）。

---

## 5. 问题清单

### 5.1 【中】CLI 未复用 `SqlKnowledgeStore`，存在两套导入实现

- 证据：`taxonomy.py` 全文无 `SqlKnowledgeStore`；`cli.py:191` 直接 `Database(database_url)`；`service.py:863` 另有 `SqlKnowledgeStore.import_graph()` 供 HTTP 导入使用。
- 影响：同一份 `knowledge_nodes/knowledge_edges` 有两个写入者，校验与计数语义已出现差异（见 5.4）。后续若给 store 增加约束/审计字段，CLI 不会自动继承，容易漂移。
- 现状评级：不阻塞当前功能（ORM 与表一致，服务能读），但“同一写库路径”的说法应修正为“同一 ORM/表，不同封装”。

### 5.2 【高】`graph_version` 不参与幂等键，换版本重导会原地覆盖旧版本

- 证据：`_lookup_nodes` 只按 `(stage_tag, code)` 查（taxonomy.py:1137-1147）；`_upsert_node_chunk` 命中后执行 `row.graph_version = node.graph_version`（taxonomy.py:1184）。实测 audit-1 → audit-2 后节点全变 audit-2，audit-1 行消失。
- 影响：无法保留历史图谱版本，也无法回滚；`--graph-version` 实际是“整表改标签”，与 8.4 规则“版本写入每一行”的意图（可追溯）不符。
- 附带：边不更新版本（`_existing_edges` 跳过，taxonomy.py:1310-1319），导致同一批数据在换版本后出现 **节点=audit-2、边=audit-1** 的版本分叉。

### 5.3 【中】边去重忽略 `graph_version` 与 `weight`，上游权重调整不生效

- 证据：`_existing_edges` 查询条件仅 `from_node_id/to_node_id/relation_type`（taxonomy.py:1281-1288），命中即 `edges_skipped`，不更新 `weight/source_ref`。
- 影响：cn-math-taxonomy 若修正边权重，重复导入只会 skipped，库内仍旧值；只能删表重灌。

### 5.4 【低】CLI 与 HTTP `import_graph` 的校验语义不一致

- HTTP 路径：边引用未知 code → `ValidationFailed(unknown_code)`，整事务失败（service.py:889-903）。
- CLI 路径：边的悬空引用会报错（`_raise_dangling`，taxonomy.py:1243-1259），但 **parent 缺失只记 warning、`parent_id` 留空**（taxonomy.py:1204-1237）。
- 影响：同一份数据经两个入口得到不同结果；CLI 的“成功”可能包含静默降级的父子关系。

### 5.5 【低】读取服务不按 `graph_version` 过滤

- 证据：`prerequisite_ids` 仅按 `node_id` + `relation_type` 遍历（service.py:307-345），没有版本谓词；表上也没有“当前版本”指针。
- 影响：当前因 5.2 不会产生多版本节点，暂不触发；一旦将来改为按版本共存，遍历可能跨版本混读。节点/边表也没有 `(code, graph_version)` 或 `(from,to,relation,graph_version)` 唯一约束（导入器靠应用层去重）。

### 5.6 【提示】审计样本非真实上游数据

- `tests/fixtures/taxonomy_sample.json` 的 `meta` 明确写明“手工构造……不是 cn-math-taxonomy，也不是任何真实上游数据”，`license` 为 `fixture-only`。
- 本次只验证“导入管道 + 服务读取”的集成正确性；真实 cn-math-taxonomy 的字段映射、许可证归档（`--license-ref` 缺省时仅告警）、数据规模/环检测表现均未覆盖。

### 5.7 【提示】CLI 绕过模块生命周期

- `cli.py:_run()` 自建 `Database`，不执行 `ModuleRegistry.startup`/`KnowledgeModule.startup`，因此不经过 store 注册、配置校验等启动逻辑；但使用了同一 `settings.database_url` 解析，实际落库目标一致（本次以显式 `--database-url` 验证）。

---

## 6. 最终判定

- **“导入后图谱服务能读到”**：✅ 已用公开契约实测（n05 → n01/n02/n03），非仅代码推断。
- **“走同一写库路径”**：⚠️ 需精确表述——共用 `Database` 引擎、`Database.session()` 事务、`KnowledgeNode/KnowledgeEdge` ORM 模型和同一张表；但**不经过 `SqlKnowledgeStore`**，`SqlKnowledgeStore.import_graph()` 构成第二套并行导入实现。
- **“无私有写路径”**：✅ importers 内无 raw SQL（无 `INSERT INTO`、无 `text()`），全部 ORM 写入。
- 主要风险集中在 **graph_version 版本语义（5.2）** 与 **双实现漂移（5.1/5.4）**，建议后续以“store 单写入口 + 版本进键/加唯一约束”收敛；本次按只读要求未做任何代码修改。

---

## 7. 只读声明

- 未修改任何源码、配置、迁移或测试文件。
- 临时库 `_audit_tax.db` 已删除（含 `-wal/-shm`）。
- 本报告为唯一写入的文件，路径：`docs/audits/integration-taxonomy.md`。