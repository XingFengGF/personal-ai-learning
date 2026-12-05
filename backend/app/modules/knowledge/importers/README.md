# `knowledge.importers` — 真实知识图谱导入器

把外部 taxonomy（项目书 8.4 里的 `cn-math-taxonomy` 一类）结构化导入
`knowledge_nodes` / `knowledge_edges`，并写入 8.4 规则 3/4 要求的
`source_ref`、`license_ref`、`graph_version`。

## 这个仓库不内置上游数据

- 本目录**只有代码**。上游数据要你自己获取、自己核对许可证、自己归档；
  本仓库不提供下载镜像、不内置副本、不生成"看起来像真的"数据。
- `backend/tests/fixtures/taxonomy_sample.json|.jsonl` 是 **12 节点 / 12 边的手写
  fixture**，每条记录都标了 `fixture`，只用于测试导入器；它们不是
  cn-math-taxonomy，也不是任何上游数据。
- `app/modules/knowledge/seed.py` 是 10 个手写示例节点（`internal-seed`），
  同样不是真实图谱。

## 快速开始

```bash
cd backend

# 1. 先看帮助
uv run python -m app.modules.knowledge.importers.cli --help

# 2. 干跑：只解析 + 校验 + 统计，不写库
uv run python -m app.modules.knowledge.importers.cli \
  --path ../data/cn-math-taxonomy.json \
  --stage-tag middle --subject math \
  --source-ref "cn-math-taxonomy@vYYYY.MM.DD" \
  --graph-version "middle-math-YYYY.MM" \
  --license-ref "数据许可证已归档：docs/integrations/licenses/..." \
  --dry-run

# 3. 去掉 --dry-run 真正写入
```

字段映射、格式细节、许可证核对清单、与项目书 8.4 的对应、常见错误见
`docs/integrations/cn_math_taxonomy.md`。

## 模块结构

| 文件 | 职责 |
| --- | --- |
| `mapping.py` | 字段别名表、`--mapping` 解析、缺字段报错（指出字段名/别名/记录序号） |
| `taxonomy.py` | 格式识别（JSON/JSONL/CSV）、校验、幂等 upsert、事务、统计 |
| `cli.py` | 命令行入口（退出码：0 成功 / 2 输入问题 / 1 其他异常） |

Python API：

```python
from app.modules.knowledge.importers import import_taxonomy

report = await import_taxonomy(
    db, "data/cn-math-taxonomy.json",
    stage_tag="middle", subject="math",
    source_ref="cn-math-taxonomy@v2025.01.01",
    graph_version="middle-math-2025.01",
    dry_run=True,
)
print(report.as_dict())
```

## 不要做

- 不要把上游整库提交进仓库（体积与许可证都不合适）。
- 不要删除 `license_missing` 警告后假装导入合规：许可证要书面归档。
- 不要用 `seed.py` 的数据冒充当次导入结果。