# 开源项目代码复用与许可合规审计

> 审计日期：2026-12-06　｜　范围：15 个候选项目　｜　性质：**只读审计**（未改动任何代码，未做 git 操作）
>
> 取证方式：GitHub REST API（`/repos`、`/contents`）、jsDelivr CDN（`cdn.jsdelivr.net/gh/<owner>/<repo>@<ref>/LICENSE`）、PyPI JSON API（`pypi.org/pypi/<pkg>/json`）、GitHub 仓库页面。
> 原文抓取失败或仓库无 LICENSE 文件的，一律标「未确认」或「无许可」，**不凭印象补文本**——延续 `docs/licenses/README.md` 的既定原则。

---

## ① 一页结论：四分类

本项目定位：**内部自用 / 小规模团队**的 Web 服务，部署在自建树莓派，不对外分发二进制、不售卖 SaaS。

| 分类 | 数量 | 项目 | 一句话理由 |
|---|---:|---|---|
| **A. 可安全复制代码** | **8** | `demetrius-edelin/tutor`、`Li-Evan/BloomTutor`、`SunnyBoy-y/LearnGraph`、`vesperchinn/learn-anything-skill`、`d-wwei/learn-anything`、`SirhanMacx/Claw-STU`、`microsoft/AI-For-Beginners`、`rohitg00/ai-engineering-from-scratch` | 全部 MIT，仓库有 LICENSE 原文；复制只需保留版权声明 + 许可全文 |
| **B. 只能依赖引入** | **2** | `HKUDS/DeepTutor`、`CAHLR/OATutor`（平台） | 许可允许复制，但整仓跨栈（TS+Python / ReactJS+Firebase），复制 = 承接维护分叉 + 额外声明义务，不如进程隔离地用 |
| **C. 只能抄思路** | **1** | `CAHLR/OATutor-Content`（内容库） | **CC BY 4.0**，是内容不是代码；可用但必须逐条署名，且**不可整库并入我们题库** |
| **D. 必须排除** | **4** | `omnijk/dsh-learn-expert`、`duncan-buildroom/freeskills`、`princ3kr/Notebook-LM-Mini`、`shreeya-g10/concept-dependency-learning-path` | 无 LICENSE 文件 = 保留所有权利；其中 dsh-learn-expert 的上游本身也无许可 |
| 合计 | 15 | | |

### 三句话回答核心问题

1. **能不能直接复制？** MIT 的 8 个可以（保留声明即可）；Apache-2.0 的 DeepTutor 法律上也可以，但工程上不建议整仓复制；CC BY 的内容库不能当代码用；4 个无许可项目**一行都不能抄**。
2. **「内部自用」能不能无视许可？** 对 MIT/Apache-2.0：本来就不需要「无视」，义务很轻，照做即可。对 **AGPL-3.0：不能**——第 13 条把「通过网络与用户交互」直接视同分发，内部成员也是「用户」。
3. **本次 15 个项目里有 AGPL 吗？** **没有。** 但仓库里已有两条 AGPL 规避先例（PyMuPDF 进禁用名单、USTC Gateway 明确不引），说明这条红线此前已被识别，本报告把它制度化。

---

## ② 四个必答问题

### Q1「内部自用、不分发」能否无视许可？

**结论：分许可类型看，不能一概而论。MIT/BSD/Apache-2.0 的三种情形义务几乎相同且都很轻；GPL/AGPL 才是真正会因部署形态而改变结论的。**

#### 情形对照表

| 许可 | (a) 本机跑，不提供网络服务 | (b) **对团队内部成员提供 Web 服务（我们的情况）** | (c) 对外部用户提供服务 |
|---|---|---|---|
| **MIT / BSD / ISC** | 无义务（连声明都不必对外展示，但建议保留） | 无额外义务；**保留版权声明与许可全文** | 同左，无额外义务 |
| **Apache-2.0** | 保留 LICENSE、版权与归属声明 | 同左 + **修改过的文件需显著声明「已修改」**；上游若有 NOTICE 需转发 | 同左 |
| **GPL-3.0** | **无义务**（未分发，纯内部使用） | **无义务**——内部使用不构成 GPL 意义上的「分发」 | 分发即触发：须提供完整对应源码，衍生作品整体 GPL |
| **AGPL-3.0** | 无义务（无网络交互） | **触发义务**：向这些内部用户提供对应源码 | 同左，且面向公众时义务更实质 |

#### 为什么 AGPL 是分水岭：第 13 条

AGPL-3.0 相对 GPL-3.0 只多了一条（§13 Remote Network Interaction），但这一条改变了整个判定逻辑：

> 「……if you modify the Program, your modified version must prominently offer all users interacting with it remotely through a computer network …… an opportunity to receive the Corresponding Source of your version……」

拆成三个要点：

1. **触发条件是「网络交互」，不是「分发副本」。** GPL 下「把服务跑在内网、不把二进制给任何人」= 不分发 = 无义务。AGPL 下同一动作**已经触发**源码提供义务。这是两者唯一但决定性的差异。
2. **「用户」不区分内部外部。** §13 说的是「all users interacting with it remotely」，团队成员通过浏览器访问就是 interacting。所以 **(b) 情形不能豁免**——这一点最容易误判。
3. **真正致命的不是「提供源码」，而是「衍生作品」的范围。** 如果只是原样运行 AGPL 程序并附上上游源码链接，成本极低。但如果我们的代码与 AGPL 程序**结合成单一作品**（同进程 import、静态链接、深度耦合的插件），整个作品可能被认定为衍生作品 → **我们自研的闭源代码也要按 AGPL 开放**。

#### 对我们的操作性结论

- **绝不**把 AGPL 代码以 `import` / 复制函数 / 内嵌模块的方式并入 `backend/app/`。
- 若确需 AGPL 能力，只允许**进程隔离**：独立服务 + HTTP/CLI 调用，我们侧不修改、不链接、不分发其代码。
- 已有先例与此一致：`docs/gap/open-source-orchestration.md` 记录 PyMuPDF（AGPL）被放进 `scripts/check_boundaries.py` 的禁用名单，USTC Gateway（AGPLv3）明确不引。
- **AGPL 与「内部自用」不冲突的部分**：如果只是自己电脑上跑着玩、不给任何人开端口，§13 不触发。但我们的形态是 (b)，**不适用**。

---

### Q2 三种复用方式的义务差别

#### 方式一：复制代码文件进仓库（vendoring）

| 许可 | 必须做的动作 |
|---|---|
| **MIT** | ① 保留原版权声明（`Copyright (c) <year> <author>`）；② 保留许可全文；③ 放在被复制文件顶部，或集中放 `THIRD_PARTY_NOTICES.md` + `LICENSES/MIT-<owner>-<repo>.txt` 并在文件头注释指向它 |
| **Apache-2.0** | ① 保留 `LICENSE` 副本；② 保留所有版权、专利、商标、归属声明；③ **修改过的文件加显著修改声明**（如文件头 `Modified from <repo>@<commit>, changes: ...`）；④ **仅当上游提供 `NOTICE` 文件时**才需转发其内容（§4(d)）；⑤ 注意其专利授权条款与终止条款 |
| **CC BY 4.0（内容）** | 署名作者 + 许可名 + 链接 + 是否修改；**不能**暗示原作者背书；**不能**把 CC BY 内容当作代码许可使用 |
| **无 LICENSE** | **禁止复制**。默认「保留所有权利」，连「注明出处」都不足以取得授权 |

> 本次核查的关键事实：**DeepTutor 根目录没有 `NOTICE` 文件**（只有它自己的 `THIRD_PARTY_NOTICES.md`，那是它的第三方声明，不是 Apache NOTICE）。因此我们复制其代码时**不需要**转发 NOTICE，但 LICENSE 与修改声明仍然必须。

#### 方式二：作为依赖引入（pip / npm）

- **MIT / Apache-2.0**：无额外义务，包内自带 LICENSE。
- **但合规上仍需登记**：本项目已有 `docs/licenses/inventory.json` + `backend/scripts/license_check`（deny-by-default，GPL 家族显式拒绝），新依赖必须登记，否则 CI 退出码 1。
- **注意传递依赖**：`pip install` 拉进来的子依赖同样要过门禁；`license_check --include-optional` 目前预期是红的（`pyedmine` 许可结论冲突，按 UNKNOWN 处理）。
- **依赖引入 ≠ 可以改它**：改了 site-packages 里的代码就是「修改」，Apache-2.0 的修改声明义务随之而来。

#### 方式三：只抄思路 / 算法重写

- **不受版权保护**：思想、算法、数学公式、业务流程、功能需求、API 形状（思想/表达二分法）。FSRS 调度公式、BKT 更新式、知识图谱建边策略这类**属于思路层**，重写实现无版权义务。
- **受保护**：具体代码表达、注释文字、变量与函数命名的独特组合、文档与提示词文本、测试用例的具体构造。
- **「重写」的判定标准**：净室实践——不逐行翻译、不复制注释、不沿用其独特命名与文件结构；能说清「我是照论文/公式实现的」而不是「我照着它的 .py 改的」。
- **专利风险另算**：算法可能被专利覆盖。Apache-2.0 含明示专利授权（对我们有利），MIT **不含**明示专利条款。抄 MIT 项目的算法思路时，专利风险需单独评估（本项目为内部自用，实际风险低，但对外商业化前要复评）。
- **提示词（prompt）是灰色地带**：提示词文本通常受版权保护，但「授课节奏 = 讲一段 + 问一题」这种**模式**不受保护。可以借鉴模式，不要整段复制提示词原文。

#### 动作清单速查

```
复制 MIT 代码    → 文件头版权声明 + 许可全文 + 登记 THIRD_PARTY_NOTICES.md
复制 Apache 代码 → 上述 + 修改声明 + （有 NOTICE 才转发）
依赖引入         → inventory.json 登记 + license_check 绿
抄思路重写       → 无义务，但保留「参考来源」注释（诚实标注，非法律要求）
无 LICENSE       → 不复制、不 import、不翻译，只读 README 了解思路
```

---

### Q3 我们自己没有 LICENSE 文件，有什么影响？

**先说结论：不影响我们「接收」别人的代码；影响的是我们自己的权属清晰度与将来开源的可行性。**

#### 1）会不会影响接收 MIT/Apache 代码？——**不会**

许可义务是**单向**的：上游授予我们权利，我们履行署名等义务。**接收方自己有没有 LICENSE 与能否接收无关**——就像你不需要先有房产证才能签租房合同。

唯一需要注意的是：如果将来我们**分发**了包含 MIT 代码的产物，仍要满足 MIT 的署名要求——但这与我们自己有没有 LICENSE 无关。

#### 2）会不会影响我们自己代码的归属与后续开源？——**会，有两个真实风险**

- **默认状态是「保留所有权利」**：没有 LICENSE，别人（包括将来的合作方）在法律上不能使用、修改、分发我们的代码。内部自用没问题，但一旦想开源、想被别人引用、想作为作品集展示，就必须先补许可。
- **贡献者权属不清晰**：多人协作时，若无贡献者协议（CLA/DCO），每个贡献者各自持有其贡献的版权。将来开源需要**全体贡献者同意**；若有人失联，就是硬阻塞。这是比「没 LICENSE」更隐蔽的坑。
- 附带说明：`backend/pyproject.toml` 无 `license` 字段、`[tool.uv] package = false`（不作为包发布）——对一个私有应用而言**这是合理状态**，不必为了「看起来规范」硬塞一个开源许可。

#### 3）建议动作

| 建议 | 放哪 | 说明 |
|---|---|---|
| **补一个「权属声明」文件** | 仓库根 `LICENSE` 或 `NOTICE` | 私有项目**不要**套 MIT/Apache。写 `Copyright (c) 2026 <主体>. All rights reserved. Proprietary and confidential.` 明确「非开源」即可。若将来要开源，再换成 OSI 许可 |
| **建 `THIRD_PARTY_NOTICES.md`** | 仓库根（与 `LICENSE` 同级） | 集中登记所有 vendored 代码 + 关键依赖的署名。与 `docs/licenses/inventory.json`（依赖维度）互补：**一个是「抄进来的代码」，一个是「装进来的包」** |
| **把「复制代码」纳入门禁** | `backend/scripts/license_check` 扩展 | ⚠️ **当前最大缺口**：现有门禁只扫 `pyproject.toml` / `package.json`，**复制进仓库的代码完全不经过检查**。建议加一个 `vendored.json` 清单 + 文件头 SPDX 标记扫描 |
| **原文归档** | `docs/licenses/pypi/`、`docs/licenses/npm/`、新增 `docs/licenses/vendored/` | `docs/licenses/README.md` 里已列为 TODO，本次抓到的原文可直接落盘 |

---

## ③ 逐项目许可详情

> 「原文摘录」控制在 2 行以内；抓不到的一律标「未确认」。

### 优先级高

#### 1. `HKUDS/DeepTutor` — **Apache-2.0**（已确认）

- 证据：GitHub API `license.spdx_id = "Apache-2.0"`；`/contents/` 根目录存在 `LICENSE`（11408 bytes）。
- **NOTICE 核查结论：根目录无 `NOTICE` / `NOTICE.md`。** 只有 `THIRD_PARTY_NOTICES.md`（5165 bytes），那是它自己的第三方声明，**不是** Apache-2.0 §4(d) 意义上的 NOTICE 文件。
- 原文摘录（LICENSE 首行）：`Apache License Version 2.0, January 2004 http://www.apache.org/licenses/`
- 备注：约 65.7k star，Python + TypeScript 双栈，含 `apps/` `packages/` `web/` `deeptutor/` 多包结构。整仓复制成本极高。
- 结论：**可复制**（需 LICENSE + 修改声明，**无需**转发 NOTICE）；工程上建议走 **B 类：依赖/进程隔离**。

#### 2. `demetrius-edelin/tutor` — **MIT**（已确认）

- 证据：GitHub API `license.spdx_id = "MIT"`；TypeScript；默认分支 `master`；约 8 star。
- 原文摘录：`MIT License` / `Permission is hereby granted, free of charge, ...`
- 结论：**可安全复制**（保留版权声明 + 许可全文）。注意体量小、星数低，成熟度需自行评估。

#### 3. `Li-Evan/BloomTutor` — **MIT**（已确认）

- 证据：GitHub API `license.spdx_id = "MIT"`；Python；约 349 star；仓库实际名为 `Li-Evan/BloomTutor`（大小写与 `li-evan/bloomtutor` 指向同一仓库）。
- 原文摘录：`MIT License`
- 结论：**可安全复制**。注意其内容形态含「Claude Code skill + 自托管 Web 应用」两部分，skill 文本（提示词）属于表达，整段复制需署名，建议只借模式。

#### 4. `CAHLR/OATutor`（平台）vs `CAHLR/OATutor-Content`（内容库）— **许可不同，这是关键**

| | 平台 `OATutor` | 内容库 `OATutor-Content` |
|---|---|---|
| 许可 | **MIT**（GitHub API 确认） | **CC BY 4.0**（README 明文） |
| 性质 | ReactJS + Firebase 代码 | 题目、提示、脚手架、`skillModel.json`、`coursePlans.json` |
| 我们能用 | 复制代码（保留声明） | 只能署名使用，**不可整库并入题库** |

- 内容库 README 原文摘录：`All content in this repository is made available under the Creative Commons Attribution 4.0 International (CC BY 4.0) license.`
- 内容库 API `license` 字段为 `null`、根目录**无 `LICENSE` 文件**——许可声明只写在 README 里。这类「许可只在 README」的情况，**取 README 原文为准并归档**，不要因为 API 显示 null 就判成无许可。
- 结论：**平台 = B 类（依赖引入）**，ReactJS+Firebase 整栈与我们 FastAPI 栈不匹配；**内容库 = C 类（只能抄思路/署名使用）**。
- ⚠️ 红线（沿用 `docs/research/from-scratch-learning.md` §6）：**任何情况下不要把内容库的题目/讲义直接并入我们的题库对外提供服务**。

#### 5. `omnijk/dsh-learn-expert` — **无许可（必须排除）**

- 证据：GitHub API `license = null`；`/contents/` 根目录**无 `LICENSE`**，只有 `NOTICE.md`、`README.md`、`package.json`、`client.js`、`index.js`、`src/`、`docs/`、`locale/`。
- **`NOTICE.md` 自证上游也无许可**，原文摘录：
  > `This project is derived from omnijk/dsh-learn, which does not ship a LICENSE file.`
  > `All credit for the original design and implementation goes to the upstream author.`
- 这意味着：它是**无许可上游的 fork**，且自己也没加许可 → 双重「保留所有权利」。
- 结论：**必须排除**。连「注明出处」都不构成授权。

#### 6. `SirhanMacx/Claw-STU` — **MIT**（PyPI 确认；GitHub 仓库当前不可达）

- 证据链：
  - PyPI JSON（`pypi.org/pypi/clawstu/json`）：`license` 字段含完整 MIT 文本，`license_files: ["LICENSE"]`，`classifiers` 含 `License :: OSI Approved :: MIT License`，作者 `SirhanMacx`，最新 `4.13.2026.1`。
  - GitHub `api.github.com/repos/sirhanmacx/Claw-STU` 返回 **404 Not Found**；jsDelivr 也无法索引该仓库 → **GitHub 仓库可能已删除/改名/转私有**。
- 原文摘录（PyPI `license` 字段）：`MIT License` / `Copyright (c) 2026 SirhanMacx`
- 结论：**许可为 MIT 已确认，但代码来源以 PyPI sdist 为准**（`clawstu-4.13.2026.1.tar.gz`）。GitHub 侧标「未确认（仓库不可达）」。

### 优先级中

#### 7. `SunnyBoy-y/LearnGraph` — **MIT**（已确认）

- 证据：GitHub API `license.spdx_id = "MIT"`；jsDelivr `@0.7/LICENSE` 抓到原文。
- 原文摘录：`MIT License` / `Copyright (c) 2026 SunnyBoy-y`
- 结论：**可安全复制**。但 README 明示「早期，勿用于生产」，工程风险高于许可风险。

#### 8. `vesperchinn/learn-anything-skill` — **MIT**（已确认）

- 证据：GitHub API `license.spdx_id = "MIT"`；Python；约 28 star；Agent Skill Pack。
- 结论：**可安全复制**。注意其价值主要在**提示词与流程设计**，属于「表达」，整段搬运需署名；建议只借结构。

#### 9. `d-wwei/learn-anything` — **MIT**（已确认，**推翻了「无 LICENSE」的旧说法**）

- 证据：GitHub API `license.spdx_id = "MIT"`；jsDelivr `@main/LICENSE` 抓到完整原文。
- 原文摘录：`MIT License` / `Copyright (c) 2026 d-wwei`
- 结论：**可安全复制**。

#### 10. `duncan-buildroom/freeskills` — **无许可（必须排除）**

- 证据：GitHub API `license = null`；jsDelivr `@main/LICENSE` 返回 **404**；第三方索引站（agentlefs）亦标注「No licence file, so all rights are reserved」。
- 注意矛盾信息：某聚合站（claudeers.com）写「Free to use and modify」，但**仓库本身没有许可文件**，第三方转述不能替代授权。
- 结论：**必须排除**（不得复制其 SKILL.md 文本）。

#### 11. `shreeya-g10/concept-dependency-learning-path` — **无许可（必须排除）**

- 证据：jsDelivr `@main/LICENSE` 返回 **404**；GitHub API 侧受限于限流，但根目录文件列表（从页面可见）无 LICENSE。
- 项目自述为「Gen AI Lab project」，学术课程项目，通常不附许可。
- 结论：**必须排除**；其「概念前置依赖 + 独立验证 agent」的思路可自由借鉴（属方法层）。

#### 12. `princ3kr/Notebook-LM-Mini` — **无许可（必须排除）**

- 证据：jsDelivr `@main/LICENSE` 返回 **404**；PyPI 无同名包（404）。
- 结论：**必须排除**。可借鉴其「教材 → Neo4j 知识图谱 → 路径规划」的架构思路。

#### 13. `microsoft/AI-For-Beginners` — **MIT**（代码；内容另核）

- 证据：仓库 `LICENSE` 为 MIT（`Copyright (c) Microsoft Corporation.`），README 带 license 徽章指向 `LICENSE`。
- 结论：**代码可安全复制**（保留 Microsoft 版权声明）。
- ⚠️ **教程正文/图片可能另有 CC 条款**（微软教学类仓库常见 MIT 代码 + CC BY 内容双轨）。**未逐文件核实**，标「内容许可未确认」。

#### 14. `rohitg00/ai-engineering-from-scratch` — **MIT**（已确认）

- 证据：GitHub API `license.spdx_id = "MIT"`；`/contents/LICENSE` 存在（1070 bytes）；站点 about 页自述 `It is MIT-licensed and free forever.`
- 结论：**可安全复制**（保留声明）。同样注意：**课程文本**可能另行授权，未逐课核实。

---

## ④ 我们的合规动作清单（可勾选）

### P0 — 立刻做（防止踩线）

- [ ] **禁止复制清单落到代码层**：在 `scripts/check_boundaries.py` 增加「禁止出现以下项目代码特征」的检查，或在 `CONTRIBUTING`/`docs/licenses/README.md` 写明 4 个 D 类项目**禁止复制任何代码/提示词文本**。
- [ ] **把「vendored 代码」纳入门禁**：现有 `license_check` 只扫依赖清单，**复制进来的代码不受检查**。建议新增 `docs/licenses/vendored.json`（记录 `repo@commit`、SPDX、复制到的文件路径），并在 CI 里校验每个 vendored 文件头有 SPDX + 版权行。
- [ ] **归档本次抓到的 LICENSE 原文**：DeepTutor（Apache-2.0）、tutor / BloomTutor / OATutor / LearnGraph / learn-anything-skill / d-wwei / Claw-STU（MIT）、OATutor-Content（CC BY 4.0 README）→ 落到 `docs/licenses/vendored/`。

### P1 — 本迭代内

- [ ] **补仓库根 `LICENSE`**（私有声明，非开源许可）：`Copyright (c) 2026 <主体>. All rights reserved.`
- [ ] **建 `THIRD_PARTY_NOTICES.md`**（仓库根），登记已复制/将复制的代码；与 `docs/licenses/inventory.json` 分工：前者=抄进来的代码，后者=装进来的包。
- [ ] **DeepTutor 若确定要用**：先在 NOTICES 里登记「Apache-2.0，无 NOTICE 文件，修改文件需声明」，并固定 commit 号。
- [ ] **OATutor-Content 若要用**：逐题记录 `CC BY 4.0` 署名（作者/机构/许可链接/是否修改），**禁止整库导入题库**。
- [ ] **贡献者权属**：若团队 ≥2 人，补 `CONTRIBUTORS.md` 或 DCO（`Signed-off-by`），避免将来开源时被单个失联贡献者阻塞。

### P2 — 观察

- [ ] 复核 `AI-For-Beginners` / `ai-engineering-from-scratch` 的**课程文本**是否另有 CC 条款（本次未逐文件核实）。
- [ ] 复核 `Claw-STU` 的 GitHub 仓库去向；若已删除，以 PyPI sdist 为唯一来源并归档该 sdist 的 LICENSE。
- [ ] `license_check --include-optional` 当前预期为红（`pyedmine` 许可冲突），**不要**为了让 CI 变绿而填未核实的值。

### 三条硬规则（写进 `docs/licenses/README.md`）

1. **无 LICENSE = 保留所有权利**：不复制、不 import、不逐行翻译，只允许读 README 借鉴方法。
2. **AGPL 永不 `import`**：只能进程隔离（独立服务 + HTTP/CLI），且我们侧不修改、不链接。
3. **内容与代码分开判**：题库/讲义/提示词文本的许可 ≠ 代码许可；内容库一律不整库并入。

---

## ⑤ 未确认项清单

| # | 项目 | 未确认的点 | 建议 |
|---|---|---|---|
| 1 | `SirhanMacx/Claw-STU` | GitHub 仓库 404（可能删除/改名/私有），无法核对仓库内 LICENSE 文件 | 以 PyPI `4.13.2026.1` sdist 为来源，归档其 `LICENSE`；GitHub 侧维持「未确认」 |
| 2 | `microsoft/AI-For-Beginners` | 教程正文/图片是否另有 CC 条款（代码 MIT 已确认） | 逐文件看 README 的「License」段与 `LICENSE` 之外的声明 |
| 3 | `rohitg00/ai-engineering-from-scratch` | 同上：课程文本许可未逐课核实 | 同上 |
| 4 | `shreeya-g10/concept-dependency-learning-path` | GitHub API 受限于限流，未拿到 `license` 字段；jsDelivr 无 LICENSE（404） | 判定为「无许可」；若后续要用，需人工再核一次根目录 |
| 5 | `princ3kr/Notebook-LM-Mini` | 同上，API 限流 | 判定为「无许可」 |
| 6 | `duncan-buildroom/freeskills` | 仓库无 LICENSE（已确认）；但第三方站称「free to use」，措辞冲突 | 以仓库事实为准：**无许可** |
| 7 | `HKUDS/DeepTutor` 子目录 | 根目录无 NOTICE 已确认；未逐个子包（`apps/`、`packages/`、`web/`）核对是否夹带第三方代码的额外许可 | 若只复制单个模块，复制前再看该模块目录下有无独立 LICENSE |
| 8 | `CAHLR/OATutor-Content` 单题粒度 | README 声明 CC BY 4.0 且「每个 json 内附署名」，但未逐题抽查署名完整性 | 若真要引用，逐题校验 `attribution` 字段 |

### 取证限制说明

- GitHub REST API 在本次审计中途触发限流（`403 rate limit exceeded`，IP 183.69.141.134），后续改用 jsDelivr CDN + PyPI JSON + 页面抓取交叉验证。
- `raw.githubusercontent.com` 在本机网络环境下 `fetch failed`（不可达），jsDelivr 对无 tag 的仓库可用 `@main` 兜底，但部分仓库（freeskills / Notebook-LM-Mini / concept-dependency / Claw-STU）jsDelivr 未索引，只能靠 404 反推「无该文件」。
- **404 反推的局限**：jsDelivr 404 也可能是「未索引」而非「文件不存在」。因此第 4、5、10 项的「无许可」结论**建议人工二次确认**（浏览器打开仓库根目录看文件列表）。

---

## 附：本次审计对既有文档的修正

| 既有说法（`docs/research/from-scratch-learning.md` §6） | 本次核实 |
|---|---|
| `d-wwei/learn-anything`「有些 fork 无 LICENSE，只能读思路」 | **有 MIT LICENSE**（原文已抓），可复制 |
| OATutor 内容库「CC 系，可能禁商用」 | **CC BY 4.0**，允许商用，**只需署名**（无 NC 限制） |
| dsh-learn-expert / Claw-STU「需逐个核对」 | dsh-learn-expert = **无许可（排除）**；Claw-STU = **MIT**（PyPI 确认） |
| DeepTutor「保留 LICENSE/NOTICE」 | LICENSE 需保留；**NOTICE 不存在**，无需转发 |

---

*本报告为工程合规参考，不构成法律意见。涉及对外商业化、融资尽调或大额合作时，请咨询执业律师。*
