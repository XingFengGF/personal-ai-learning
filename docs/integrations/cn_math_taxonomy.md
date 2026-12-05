# cn-math-taxonomy → `knowledge` 模块接入说明

> 范围：`backend/app/modules/knowledge/importers/**`、`backend/scripts/import_taxonomy.py`。
> 对应项目书 **8.4 两层知识图谱**（2396-2454）与 **4.4 第 0 层 BN 先验**（690-728）。
>
> **本仓库不内置、不镜像、不代下载上游数据集。** 本文只说明"拿到文件之后怎么接"。

---

## 0. 一句话结论

| 问题 | 答案 |
| --- | --- |
| 导入器在哪 | `python -m app.modules.knowledge.importers.cli`（薄入口：`python -m scripts.import_taxonomy`） |
| 支持什么格式 | JSON、JSONL、CSV/TSV；后缀优先（`.jsonl`/`.csv`），后缀不认识或没有后缀时按内容嗅探 |
| 幂等吗 | 是。节点按 `(stage_tag, code, graph_version)`、边按 `(from, to, relation_type, graph_version)` upsert；同版本重复导入不增行，换 `graph_version` 则新增一代行、旧行保留 |
| 是真实数据吗 | 不是。仓库里的 `tests/fixtures/taxonomy_sample.*` 和 `seed.py` 都是**手写小样本** |
| 缺许可证会怎样 | 导入**成功**但产出 `license_missing` 警告，`license_ref` 留空 |

---

## 1. 如何获取上游数据（自行完成，不提供镜像）

本项目不附带数据。请按下面的顺序操作，并把每一步的结果记录下来：

1. **找到上游发布渠道**：上游项目自己的代码仓库 / Release / 数据集页面。
   只从上游官方渠道获取，不要用来路不明的转载包（无法核对版本与许可证）。
2. **锁定版次**：记录发布日期与 commit/tag。8.4 要求 `source_ref =
   'cn-math-taxonomy@vYYYY.MM.DD'`，所以**日期必须来自实际版次**，不能随手写。
3. **校验完整性**：记录文件大小与 SHA-256（`Get-FileHash` / `sha256sum`），
   与原文件一起归档到 `docs/integrations/licenses/<上游名>/`。
4. **先跑干跑**：`--dry-run` 只解析校验，不写库；确认节点/边数量、警告、映射都对，
   再执行真实导入（见 §3）。
5. **归档导入记录**：把 CLI 输出（尤其 `source_ref` / `graph_version` /
   `warnings`）存进同目录的 `import-log-YYYYMMDD.txt`。

> 不提供下载链接或镜像：一是许可证状态随时会变，二是"二手包"没有版次，
> 违反 8.4 规则 3 的可回溯要求。

---

## 2. 数据格式

### 2.1 JSON（推荐）

```json
{
  "meta": {
    "source_ref": "cn-math-taxonomy@v2025.01.01",
    "license": "上游数据许可：<名称>；归档见 docs/integrations/licenses/...",
    "version": "middle-math-2025.01"
  },
  "nodes": [
    {"code": "math.middle.rational-numbers", "name": "有理数", "ordinal": 10},
    {"code": "math.middle.linear-equations", "name": "一元一次方程", "parent": "math.middle.rational-numbers"}
  ],
  "edges": [
    {"from": "math.middle.rational-numbers", "to": "math.middle.linear-equations", "weight": 1.0}
  ]
}
```

- `nodes` / `edges` 之外还可以有 `relations` / `links` 作为边的别名。
- 顶层是数组时，每条记录按"有 `from` + `to` 就是边，否则是节点"分类。
- `edges` 里的 `["a", "b"]` 二元数组会被当成 `{"from": "a", "to": "b"}`。

### 2.2 JSONL

一行一个 JSON 对象，支持三类行：

```jsonl
{"kind": "meta", "meta": {"source_ref": "cn-math-taxonomy@v2025.01.01", "license": "..."}}
{"code": "math.middle.rational-numbers", "name": "有理数"}
{"from": "math.middle.rational-numbers", "to": "math.middle.linear-equations"}
```

空行、`#` / `//` 注释行会被跳过。

### 2.3 CSV / TSV

首行是表头，逐行判断：`from` 与 `to`（或 `from_code`/`to_code`）都有值 → 边，否则 → 节点。
同一文件可以混排节点与边，空单元格视为"未提供"。

```csv
node_id,name,from,to,weight
math.middle.rational-numbers,有理数,,,
math.middle.linear-equations,一元一次方程,,,
,,math.middle.rational-numbers,math.middle.linear-equations,1.0
```

### 2.4 落库映射

| 输入（canonical） | 目标列 | 必填 |
| --- | --- | --- |
| `code`（id） | `knowledge_nodes.code` | ✅ |
| `name`（name/title） | `knowledge_nodes.name` | ✅ |
| `stage_tag` | `knowledge_nodes.stage_tag` | ✅（CLI 或节点字段） |
| `subject` | `knowledge_nodes.subject` | ✅（CLI 或节点字段） |
| `description` | `knowledge_nodes.description` | — |
| `parent_code` | `knowledge_nodes.parent_id`（按同 stage code 解析） | — |
| `ordinal` | `knowledge_nodes.ordinal` | 缺省 `(序号+1)*10` |
| `metadata` | `knowledge_nodes.metadata`（JSONB） | — |
| `from_code` / `to_code` | `knowledge_edges.from_node_id` / `to_node_id` | ✅ |
| `relation_type` | `knowledge_edges.relation_type`（仅 `prerequisite` / `unknown`） | 缺省 `prerequisite` |
| `weight` | `knowledge_edges.weight` | 缺省 `1.0` |
| 来源/许可/版本 | `source_ref` / `license_ref` / `graph_version` | 见 §5 |

---

## 3. 字段映射

### 3.1 内置别名（无需配置）

节点：`code|node_code|node_id|id|key|slug|uid|编号`、`name|node_name|title|label|名称`、
`description|desc|summary`、`parent_code|parent_id|parent`、`stage_tag|stage`、
`subject|discipline|course`、`ordinal|order|sort|seq`、`metadata|meta|extra`。

边：`from_code|from_id|from|source_code|prerequisite|先修|前置`、
`to_code|to_id|to|target_code|target|后继`、`relation_type|relation|edge_type|type`、
`weight|strength|confidence`、`from_stage_tag` / `to_stage_tag`。

### 3.2 自定义映射文件

```bash
uv run python -m app.modules.knowledge.importers.cli \
  --path upstream.json --mapping mapping.json --stage-tag middle --subject math
```

```json
{
  "node_id": "kp_id",
  "node_name": "kp_title",
  "parent_id": "kp_parent",
  "description": "kp_desc",
  "from": "prereq_from",
  "to": "prereq_to"
}
```

- 键用 canonical 名（`node_id` / `node_name` / `parent_id` / `from` / `to` …），
  值写上游文件里的真实字段名；也支持嵌套写法 `{"nodes": {...}, "edges": {...}}`。
- 值支持点路径（`"meta.title"`）。
- 显式映射优先；映射的字段不存在时回落到内置别名。
- 都映射不到 → 报错退 **2**，错误信息包含：canonical 字段、已尝试别名、记录序号、
  该记录实际字段。示例：

  ```
  节点缺少必填字段 'name'（可用 --mapping 指定来源字段） | 字段：name |
  已尝试别名：name, node_name, title, label, 名称, ... | 记录序号：3 |
  记录实际字段：code, kp_title
  ```

---

## 4. 校验清单

| 检查 | 行为 | 错误码 / 警告码 |
| --- | --- | --- |
| 缺 id（`code`） | 报错，退出 2 | `MappingError.field_name = code` |
| 缺 `name` | 报错 | `MappingError.field_name = name` |
| 缺 `stage_tag` / `subject` | 报错（可用 CLI 补） | `missing_stage_tag` / `missing_subject` |
| 同文件重复 code | 报错，指出两条记录序号 | `duplicate_code` |
| 边引用不存在的节点 | 报错（先查文件内、再查库） | `dangling_edge` |
| 自环 `a -> a` | 报错 | `self_loop` |
| `parent` 指向自身 | 报错 | `self_parent` |
| 跨 stage 边 | 报错 | `cross_stage_edge` |
| 字段类型错误（ordinal/weight） | 报错 | `invalid_field_type` |
| 不支持的关系类型（如 `related`） | **跳过该边 + 警告** | `relation_unsupported` |
| 先修环 | **导入成功 + 警告**（遍历有 visited 保护） | `cycle` |
| 缺 `license` | 导入成功 + 警告 | `license_missing` |
| 缺 `source_ref` / `graph_version` | 导入成功 + 警告 | `source_ref_missing` / `graph_version_missing` |
| `parent` 在文件和库里都找不到 | 导入成功 + 警告，`parent_id` 留空 | `parent_missing` |
| 文件里没有节点 | 导入成功 + 警告 | `no_nodes` |

**环为什么不拒绝**：公共图谱允许环（8.4 没有排除），而
`SqlKnowledgeGraphService.prerequisite_ids` 用 `visited` 保证不会死循环；
拒绝环会让上游一个错标就整批导入失败。导入器只把环统计进 `warnings` 和
`report.cycles`，交给人去抽检。

---

## 5. 与项目书 8.4 的对应

### 5.1 四条硬约束的落地

| 8.4 规则 | 导入器怎么实现 |
| --- | --- |
| 1. 题目质量最高 B，禁止 A | 导入器**不导入题目**，只导节点与先修边；题目质量等级在 `questions` 模块按 3.2 证据审核 |
| 2. 先修边按学科抽检 10% | 见 §5.3；导入器输出 `edges_created` / `cycles` / `warnings` 供抽检留痕 |
| 3. 必须记录来源与版本 | `meta.source_ref` / `meta.version` 或 `--source-ref` / `--graph-version` 写到**每一行**的 `source_ref` / `graph_version` |
| 4. 许可证按数据资产单独核 | `meta.license` 或 `--license-ref` → `license_ref`；缺失时 `license_missing` 警告，不阻断 |

### 5.2 `source_ref` / `graph_version` 的写法

```
source_ref   = 'cn-math-taxonomy@vYYYY.MM.DD'     # 版次必须来自真实发布日
graph_version= 'middle-math-YYYY.MM'              # 每次换版次都换它
license_ref  = '<许可证名称>; 归档：docs/integrations/licenses/<文件>.md'
```

- 换版本 = 新 `graph_version`：旧行**不删除、不改写**，新版本写一组新行
  （`nodes_created` = 全量节点数），因此同一版本内的节点与边 `graph_version`
  永远一致，不会出现"节点已换版、边还停在旧版"的分叉。旧状态失效由画像模块的
  `user_knowledge_states.prior_version` 负责，导入器只负责把 `graph_version`
  打进 `knowledge_nodes` / `knowledge_edges`。
- 可追溯：新版本节点的 `metadata.previous_graph_versions` 会记录同一
  `(stage_tag, code)` 在库里已经存在的其它版本（按字符串排序），从当前行就能
  往回找上一代；旧版本行本身也仍在库里，可直接按版本查询。
- 同版本重复导入：节点更新（`nodes_updated`），边按四元组 upsert——上游 `weight`
  修正会**更新**存储值（`edges_updated`），只有完全没变的边才计入
  `edges_skipped`。所以"`edges_skipped` = 全部边"才代表真正无变化。
- 读取默认最新：`KnowledgeGraphService.node_ids_for_stage` /
  `prerequisite_ids` 不传 `graph_version` 时取该 stage 的最新版本（手工创建的
  无版本节点仍可见）；显式传版本可读旧图，`prerequisite_ids` 会按
  `(stage_tag, code)` 把传入的节点 id 映射到目标版本。

### 5.3 按学科抽检先修边 10% 的方法

1. **抽样**：导入完成后，对每个学科从 `knowledge_edges` 里随机抽 10%
   （学科边数 < 50 时全抽）。抽样必须固定随机种子并记录种子，保证可复现：

   ```sql
   -- 每学科抽 10%（不足 50 条全抽），seed 固定；实际执行时替换 :stage / :subject / :seed
   WITH subject_edges AS (
     SELECT e.id, nf.code AS from_code, nt.code AS to_code
     FROM knowledge_edges e
     JOIN knowledge_nodes nf ON nf.id = e.from_node_id
     JOIN knowledge_nodes nt ON nt.id = e.to_node_id
     WHERE nf.stage_tag = :stage
       AND nf.subject = :subject
       AND e.relation_type = 'prerequisite'
   ), target AS (
     SELECT GREATEST(50, count(*) / 10) AS take FROM subject_edges
   )
   SELECT id, from_code, to_code
   FROM subject_edges
   ORDER BY md5(id::text || :seed)
   LIMIT (SELECT take FROM target);
   ```

   抽样结果必须**存盘**（`sampling-YYYYMMDD.csv`），否则人工核对无法复核。

2. **人工核对表**（每条边一行）：`from_code` / `to_code` / 是否真的是先修
   （是 / 否 / 不确定）/ 依据（教材章节或课标条目）/ 核对人 / 日期。
3. **判定**：错误率 = 判"否"的边 / 抽检边数。
   - `≤ 20%`：该学科图谱可用，记录错误率；
   - `> 20%`：**该学科不启用**，退回均匀先验
     （4.4 降级链优先级 4 / 708 行），并保留抽检记录。
4. **节点描述抽检**：每学科另外抽 5 个节点的 `name`/`description` 人工核对，
   与边抽检同表归档。
5. **归档**：`docs/integrations/licenses/<上游名>/sampling-YYYYMMDD.md`
   （抽样种子、样本清单、错误率、结论），供验收与回溯。

> 导入器不替你做抽检，也不生成抽检结论——那是人工判断，写进上面的归档文件。

---

## 6. CLI 参考

```bash
cd backend
uv run python -m app.modules.knowledge.importers.cli \
  --path <file> \
  [--format auto|json|jsonl|csv] \
  [--mapping mapping.json] \
  [--dry-run] \
  [--stage-tag middle] [--subject math] \
  [--source-ref 'cn-math-taxonomy@vYYYY.MM.DD'] \
  [--graph-version middle-math-YYYY.MM] \
  [--license-ref '许可证归档说明'] \
  [--chunk-size 500] [--commit-every 0] \
  [--database-url URL] [--json] [--quiet]
```

输出字段（`--json` 时同名字段全部在 JSON 里）：

| 字段 | 含义 |
| --- | --- |
| `nodes_created` / `nodes_updated` | 新建 / 更新（已存在同 `stage_tag + code + graph_version`）节点数 |
| `edges_created` / `edges_updated` / `edges_skipped` | 新建 / 权重或来源被修正 / 完全无变化（已存在同一四元组）的边数 |
| `ignored_edges` | 关系类型不支持而跳过的边数 |
| `cycles` | 检测到的先修回边数（不阻断导入） |
| `warnings` | `[{"code", "message", "detail"}]` 列表 |
| `graph_version` / `source_ref` / `license_ref` | 本次写入的溯源字段 |
| `dry_run` / `format` / `source` / `total_nodes` / `total_edges` | 运行信息 |

退出码：`0` 成功（含 `--dry-run`）、`2` 输入问题（解析/映射/校验）、`1` 其他异常。

### 与 HTTP 导入的关系

CLI 与 `POST /api/v1/knowledge/graph/import` **共用同一个写库核心**
`write_graph`（`backend/app/modules/knowledge/service.py`）：导入器只把解析、
校验后的数据转成 `GraphNodeSpec` / `GraphEdgeSpec` 交给它，不再自己写 SQL。
两条入口的幂等键、`graph_version` 语义和计数器一致，差异只有两点：

- HTTP 保留严格父节点校验（`parent_missing` 直接 422），CLI 是警告 + `parent_id` 留空；
- 边端点不存在时 HTTP 返回 `unknown_code`，CLI 维持历史错误码 `dangling_edge`。

### 事务与性能

- 默认**整批一个事务**：任何一条校验失败，整批回滚，库里不会留下半批数据。
- `--commit-every N` 改为每 N 行提交一次（大批量省内存），代价是失败只回滚最后一批；
  只有确认文件干净时才用。
- `--chunk-size N`（默认 500）控制内部批大小与进度打印粒度。

---

## 7. 常见错误

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `不支持的格式 'xml'` | `--format` 传了不存在的取值 | 只用 `auto` / `json` / `jsonl` / `csv` |
| `无法判断格式` | 文件没有已知后缀，内容也不像 JSON/CSV | 显式 `--format json|jsonl|csv` |
| 后缀是 `.json` 但内容是 JSONL | 后缀优先，会按 JSON 解析并报错 | 用 `--format jsonl`，或把后缀改成 `.jsonl` |
| `不是 UTF-8 文本` | 上游文件是 GBK/GB18030 | 先转码成 UTF-8（任意工具均可，例如 `iconv -f gb18030 -t utf-8 in.json > out.json`），再导入 |
| `节点缺少必填字段 'name'` | 字段名不在别名表 | 写 `--mapping`，例如 `{"node_name": "kp_title"}` |
| `节点 X 缺少 stage_tag/subject` | 文件没有学段/学科，也没给 CLI | 补 `--stage-tag` / `--subject` |
| `知识点 code 重复` | 同一 stage 下 code 撞车 | 去重；不同学段同 code 是允许的（用 `--stage-tag` 区分） |
| `边引用了不存在的知识点` | 边指向文件外、库里也没有的 code | 补齐节点，或先用增量方式导入被引用的文件 |
| `跨学段（middle != high）` | 一条边两端属于不同 stage | 公共图谱禁止跨 stage 边；拆成两条或修正数据 |
| `cycle` 警告 | 上游先修关系成环 | 正常导入；把 `detail.samples` 交给人工抽检确认 |
| `license_missing` 警告 | 没给 `license` / `--license-ref` | 核对上游数据许可并归档，补 `--license-ref` 重跑 |
| `duplicate_node_code`（HTTP 409） | 走的是 `POST /graph/import` 而不是 CLI | 二选一：API 适合小批量、不记溯源；CLI 才写 `source_ref` 等 |
| 导入成功但 `nodes_updated` = 全部 | 这是幂等更新，不是重复插入 | 正常；用 `--dry-run` 可预判 |
| `no such table: knowledge_nodes` | 目标库还没建表（CLI 不会自动迁移） | 先执行 Alembic 迁移（或测试环境 `create_all`），再导入 |
| `边引用了不存在的知识点` 且进度已打印 `nodes x/x` | 边端点在文件外、库内也没有 | 事务已整体回滚，库里没有半批数据；补齐被引用的节点后重跑 |

---

## 8. 相关代码与测试

- 导入器：`backend/app/modules/knowledge/importers/`
- 薄入口：`backend/scripts/import_taxonomy.py`
- 写库核心：`backend/app/modules/knowledge/service.py::write_graph`（CLI 与 HTTP 共用）
- 测试：`backend/tests/modules/test_taxonomy_import.py`（30 例，离线；含换版本、
  旧版本可追溯、同版本边权重修正）+ `backend/tests/modules/test_knowledge.py`
- 手写 fixture：`backend/tests/fixtures/taxonomy_sample.json` / `.jsonl`
- 示例 seed：`backend/app/modules/knowledge/seed.py`（**仅示例，不是上游数据**）

```bash
cd backend
uv run pytest tests/modules/test_taxonomy_import.py -q
uv run python -m app.modules.knowledge.importers.cli --help
uv run python -m scripts.check_boundaries
```