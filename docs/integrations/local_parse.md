# 本地优先文档解析（`local_document`）

> 2026-12-06 新增。回答五个问题：**已接入什么 / 依赖什么 / 默认是否启用 / 怎么用 / 还差什么**，
> 并给出一条可复现的验证命令。
>
> 一句话：**PDF / DOCX 先在本机进程内解析，解析不动（扫描件、复杂版面、公式）再升级到云通道；
> 不允许业务模块直接依赖任何一家供应商。**

---

## 1. 为什么加这一层

原设计里所有二进制来源都交给四个云解析通道，而这些通道出厂是
`enabled=false` + `live=false`（没有 Key、没有价目、没有合规答复）。结果是
**上传一个普通 PDF 也会失败**（`binary_source_unsupported` / `provider_disabled`），
而「导入教材 → 建题库 → 练习」是产品的第一条主链路。

因此新增内置通道 `local_document`（`app/adapters/parse/local_document.py`）：

* **不联网**：`external = False`，不经过外发白名单与 PII 脱敏闸门（因为它不出口）；
* **不猜测**：没有文本层就报告"需要云"，**不生成占位正文**；
* **可解释**：每个节点带 `metadata.confidence` / `metadata.needs_review`，整篇带 `quality` 块。

## 2. 已接入什么

| 能力 | 实现 | 说明 |
|---|---|---|
| PDF 文本层解析 | `pypdf`（BSD-3-Clause） | 逐页取文本；页数、页面尺寸进 `page_bboxes` |
| PDF 结构 | 启发式 | 标题（`1.1` / `第X章` / 字号比）、表格（≥3 列宽间隔或 `\|` 行）、公式（LaTeX 记号） |
| 扫描件判定 | 每页文本 < 15 字符计为无文本层 | 文本页占比 < 50% → `quality.needs_cloud=true` |
| DOCX 解析 | `python-docx`（MIT） | 按 body 顺序保留段落与表格的相对位置 |
| DOCX 结构 | 样式 + XML | `Heading N` → 标题层级；`w:tbl` → 表格（行列 + 单元格文本）；`w:br type=page` → 分页 |
| 公式 | OMML 文本抽取 | 只保留文本并标 `needs_review`，**不伪造 LaTeX** |
| 图片 | `a:blip` 关系 id | 生成 `figure` 节点占位，`ocr=None`（本地不做 OCR） |
| 题目结构 | 正则 | `1. ` → `question`（带 `question_no`）；`A. ` → `option`（带 `option_label`） |

统一节点形状（`structure_version = "parse-node-v1"`）：

```json
{"node_id": "...", "node_type": "heading|text|table|formula|figure|question|option",
 "content": "...", "page_no": 1, "source_page": 1, "source_bbox": null,
 "metadata": {"parser": "local_pdf", "confidence": 0.9, "needs_review": false, "level": 2}}
```

## 3. 默认启用与回退策略

`parse_policy`（`backend/app/kernel/config/defaults.json`）：

```json
{"local_first": true, "escalate_to_cloud": true,
 "local_mimes": ["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
 "local_channels": ["local_document"]}
```

流水线的候选顺序（`DocumentPipeline._step_submit`）：

```
local_document → 路由 primary → 路由 fallback → （文本来源）text_passthrough
```

* `local_first=false` 可恢复旧行为（全部走云）；
* 本地解析**抛错**（文件损坏 / 加密 / 格式不符）只会让该通道被跳过，
  云通道仍可接手；同一任务不会反复重试同一个本地坏文件（`local_parse_skipped`）；
* 本地**成功但质量不足**（`quality.needs_cloud` 或置信度 < `min_confidence`）：
  1. 配置了**且已启用**的 `fallback`（`parse_policy.escalate_to_cloud=true`）→ 自动升级到云通道，
     `payload.fallback_reason = "local_quality"`；外部通道接二进制还需 `allow_unscrubbed_binary`；
  2. 没有可用云通道 → 有正文时**保留结果**并给所有节点打 `needs_review`；
     完全没正文（纯扫描件）→ 任务失败为 `needs_cloud_parse`，**不产出假内容**。

## 4. 怎么用

两步：先建文档（只落库，`status=pending`），再触发解析（真正跑流水线）：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ingestion/documents \
  -H "X-User-Id: <uuid>" -H "X-Space-Id: <uuid>" -F "file=@教材.pdf"
curl -X POST http://127.0.0.1:8000/api/v1/ingestion/documents/<doc-id>/parse \
  -H "X-User-Id: <uuid>" -H "X-Space-Id: <uuid>"
```

看路由与通道状态：`GET /api/v1/ingestion/parse/config`（`local_document_channel` 与
`parse_policy` 都在返回里，`providers[]` 现在带 `capabilities` / `formats` / `pricing` / `compliance`）。

## 5. 验证命令与状态

```bash
cd backend
uv run pytest tests/modules/test_local_parse.py -q          # 21 passed（含评审新增 4 条）
uv run pytest tests/modules/test_ingestion.py tests/modules/test_ingestion_binary.py -q
```

| 项 | 状态 |
|---|---|
| 普通 PDF 本地解析 | ✅ 已实测（自造合规 PDF，含标题/表格/公式判定） |
| DOCX 本地解析 | ✅ 已实测（标题层级 / 表格 / 题号 / 选项 / 公式文本） |
| 扫描件降级 | ✅ 已实测（无文本层 → `needs_cloud_parse`，零节点、零编造） |
| 云通道升级 | ✅ 已用**进程内假通道**验证接线；⏳ 真实供应商仍未接。真实 `external=True` 通道收到二进制时会被 `pii_binary_unscrubbed` 拦住（需显式 `pii_policy.allow_unscrubbed_binary=true`），这是设计而非 bug |
| 中文 PDF 正文 | 🟡 依赖 PDF 内嵌字体与编码；测试用 ASCII 造件，中文教材需真实样本回归 |
| OCR / 手写 | ⏳ 本地不做（明确不引入视觉模型）；只能走云通道 |

## 6. 还差什么

1. **真实样本回归**：K12 扫描卷、双栏论文、含公式的 PDF 尚无真实文件集，
   当前阈值（每页 15 字符、文本页占比 0.5、路由 `min_confidence` 0.70/0.75）是工程默认值，需用真实数据校准。
2. **PDF 表格结构化**：现在只把"多列宽间隔"标记为 table 并 `needs_review`，
   没有单元格划分与合并还原。
3. **公式 LaTeX 还原**：本地只保留原始文本，转换必须走云通道或后续离线模型。
4. **图片内容**：只占位，不下载、不 OCR、不入对象存储。
5. **PDF 页码/坐标**：`bbox_available=false`；需要坐标下游（高亮、定位）时必须接云通道。

---

## 7. 评审修复（2026-12-07）

合并前对 PR #1 做了独立复验，修掉三处「功能只通一半」的问题：

| 问题 | 修复 | 验证 |
|---|---|---|
| `uv.lock` 被整体改写成清华镜像源（与功能无关的供应链变更） | 用 `uv lock --default-index https://pypi.org/simple` 重新生成；相对 `main` 只多 `pypdf` / `python-docx` / `lxml` 三个包（136 行） | `uv lock --check` exit 0；`grep pypi.tuna` 为 0 |
| DOCX 适配器可用，但上传白名单只有 PDF/PNG/JPEG，API 上传 `.docx` 直接 422 | `parse_upload.mime_whitelist` 与 `BINARY_MIME_WHITELIST` 加入 DOCX；**`.docm` 宏变体仍拒绝** | `test_default_upload_policy_accepts_pdf_and_docx` / `test_docm_macro_variant_is_still_rejected` |
| 20 MB 上传可换出超大页数 / 高压缩比 zip，长时间占用 worker 线程 | 本地解析加硬上限：PDF ≤ 300 页、DOCX 解压后 ≤ 256 MB、条目 ≤ 5000；超限抛 `ProviderDisabled`，云通道仍可接手 | `test_pdf_page_cap_rejects_oversized_document` / `test_docx_uncompressed_cap_rejects_zip_bomb` |

另修正 `docs/licenses/inventory.{json,md}` 的版本号（`pypdf 5.9.0` / `python-docx 1.2.0`，与 lock 一致；`lxml` 是传递依赖，按仓库口径不单列）。

