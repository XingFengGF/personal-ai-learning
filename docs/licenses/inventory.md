# 第三方依赖许可证清单（inventory）

> 本文件由 [`backend/scripts/license_check.py`](../../backend/scripts/license_check.py)
> 的 `--render-md` 从 [`inventory.json`](inventory.json) 生成，**不要手改**。
> 改许可证信息请改 `inventory.json`，然后执行
> `cd backend && uv run python -m scripts.license_check --render-md`。
> 归档规则见 [`README.md`](README.md)，白名单见 [`allowlist.json`](allowlist.json)。

口径：

- 只登记 **直接依赖**（含 dev / 可选），不展开传递依赖；传递依赖由各自的直接依赖负责。
- 许可证只写 SPDX 名称与出处，**不复制上游 LICENSE 原文**；原文未归档的条目统一标 `TODO`。
- 默认门禁只检查 `backend/pyproject.toml` 与 `frontend/package.json`；
  `requirements-eval.txt` / `requirements-offline.txt` 里的可选依赖需要 `--include-optional`。
- `UNKNOWN` 会让门禁失败（`--include-optional` 模式下立即生效）；不要为了通过而猜许可证。

| 范围 | 数量 | 门禁口径 |
| --- | --- | --- |
| 后端 | 19 | 默认检查 |
| 前端 | 9 | 默认检查 |
| 可选离线/评估 | 9 | 仅 `--include-optional` |
| 合计 | 37 | — |

## 后端（backend/pyproject.toml）

| 包名 | 版本 | 许可证 | 来源 | 状态 | LICENSE 原文 / 获取方式 |
| --- | --- | --- | --- | --- | --- |
| `aiosqlite` | 0.22.1 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/aiosqlite-0.22.1.dist-info/licenses/ |
| `alembic` | 1.20.1 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/alembic-1.20.1.dist-info/licenses/ |
| `arq` | 0.28.0 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/arq-0.28.0.dist-info/licenses/LICENSE（本地已存在，sha256 f72b9425e837e0cf59b335f6a37e6eb916bcf02544d756168d136139627e3483，与上游一致，待复制到 docs/licenses/pypi/arq/ 归档） |
| `asyncpg` | 0.32.0 | Apache-2.0 | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/asyncpg-0.32.0.dist-info/licenses/ |
| `bcrypt` | 4.3.0 | Apache-2.0 | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/bcrypt-4.3.0.dist-info/licenses/ |
| `fastapi` | 0.165.1 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/fastapi-0.165.1.dist-info/licenses/ 或 sdist 内 LICENSE |
| `httpx` | 0.29.0 | BSD-3-Clause | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/httpx-0.29.0.dist-info/licenses/ |
| `pydantic` | 2.14.4 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/pydantic-2.14.4.dist-info/licenses/ |
| `pydantic-settings` | 2.16.4 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/pydantic_settings-2.16.4.dist-info/licenses/ |
| `pyjwt` | 2.15.1 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/pyjwt-2.15.1.dist-info/licenses/ |
| `pypdf` | 5.9.0 | BSD-3-Clause | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/pypdf-5.9.0.dist-info/licenses/ |
| `pytest` | 8.4.2 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/pytest-8.4.2.dist-info/licenses/ |
| `pytest-asyncio` | 0.26.0 | Apache-2.0 | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/pytest_asyncio-0.26.0.dist-info/licenses/ |
| `python-docx` | 1.2.0 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/python_docx-1.2.0.dist-info/licenses/ |
| `rapidfuzz` | 3.14.7 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/rapidfuzz-3.14.7.dist-info/licenses/ |
| `redis` | 6.4.0 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/redis-6.4.0.dist-info/licenses/ |
| `sqlalchemy` | 2.0.58 | MIT | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/sqlalchemy-2.0.58.dist-info/licenses/ |
| `sympy` | 1.14.0 | BSD-3-Clause | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/sympy-1.14.0.dist-info/licenses/LICENSE |
| `uvicorn` | 0.55.0 | BSD-3-Clause | backend/pyproject.toml | 已登记（原文待归档） | TODO：backend/.venv/Lib/site-packages/uvicorn-0.55.0.dist-info/licenses/ |

## 前端（frontend/package.json）

| 包名 | 版本 | 许可证 | 来源 | 状态 | LICENSE 原文 / 获取方式 |
| --- | --- | --- | --- | --- | --- |
| `@types/react` | 18.3.32 | MIT | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/@types/react/LICENSE（DefinitelyTyped，已存在，未归档） |
| `@types/react-dom` | 18.3.1 | MIT | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/@types/react-dom/LICENSE（已存在，未归档） |
| `@vitejs/plugin-react` | 4.3.4 | MIT | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/@vitejs/plugin-react/LICENSE（已存在，未归档） |
| `react` | 18.3.1 | MIT | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/react/LICENSE（已存在，未归档） |
| `react-dom` | 18.3.1 | MIT | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/react-dom/LICENSE（已存在，未归档） |
| `react-router-dom` | 6.30.6 | MIT | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/react-router-dom/LICENSE.md（已存在，未归档） |
| `typescript` | 5.7.2 | Apache-2.0 | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/typescript/LICENSE.txt（已存在，未归档） |
| `vite` | 6.4.6 | MIT | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/vite/LICENSE.md（已存在，未归档） |
| `vitest` | 2.1.9 | MIT | frontend/package.json | 已登记（原文待归档） | TODO：frontend/node_modules/vitest/LICENSE（已存在，未归档） |

## 可选离线/评估依赖（requirements-eval.txt / requirements-offline.txt）

| 包名 | 版本 | 许可证 | 来源 | 状态 | LICENSE 原文 / 获取方式 |
| --- | --- | --- | --- | --- | --- |
| `edmine` | 1.0.0 | MIT | backend/requirements-eval.txt | 已登记（原文待归档） | TODO：sdist edmine-1.0.0.tar.gz 内 LICENSE（sha256 fc84421fcf968a696680dacf66ad53db769f699f557690127c5ccb3f6358cfdb；sdist 整包 sha256 f1102c6f32e934de19a11fa0854cd44d559d96591e3cfc2c212de826d1fb0aec），归档到 docs/licenses/pypi/edmine/ |
| `fsrs` | >=6.0,<7.0（uv.lock 未收录） | MIT | backend/requirements-offline.txt | 已登记（原文待归档） | TODO：离线 venv 内 fsrs-*.dist-info/licenses/，或 sdist 内 LICENSE |
| `fsrs-optimizer` | >=5.0,<6.0（uv.lock 未收录） | BSD-3-Clause | backend/requirements-offline.txt | 已登记（原文待归档） | TODO：离线 venv 内 fsrs_optimizer-*.dist-info/licenses/，或上游 https://github.com/open-spaced-repetition/fsrs-optimizer v5.7.3 LICENSE（sha256 2604c7d519c6a579a7e24f09b218460b12d0d27da2eb0aa3fee09d5891511fa1） |
| `numpy` | >=1.26,<3.0（uv.lock 未收录） | BSD-3-Clause | backend/requirements-offline.txt | 已登记（原文待归档） | TODO：离线 venv 内 numpy-*.dist-info/licenses/ |
| `pandas` | >=2.2,<3.0（uv.lock 未收录） | BSD-3-Clause | backend/requirements-offline.txt | 已登记（原文待归档） | TODO：离线 venv 内 pandas-*.dist-info/licenses/ |
| `py-irt` | >=0.4,<1（uv.lock 未收录） | MIT | backend/requirements-eval.txt | 已登记（原文待归档） | TODO：离线评估 venv 内 py_irt-*.dist-info/licenses/（首次 import 前），或上游 https://github.com/nd-ball/py-irt LICENSE（sha256 7a29ffb07ca0727c1abbfbfd13b0530c6de4f7ab98f27cab83052a55b17a669a） |
| `pybkt` | >=1.5,<2（uv.lock 未收录） | MIT | backend/requirements-eval.txt | 已登记（原文待归档） | TODO：离线评估 venv 内 pybkt-*.dist-info/licenses/，或 sdist 内 LICENSE（首次 import 前） |
| `pyedmine` | v1.0.0（git tag；uv.lock 未收录；PyPI 发行名 edmine==1.0.0） | MIT | backend/requirements-eval.txt | 已登记（原文待归档） | TODO：归档 https://api.github.com/repos/ZhijieXiong/pyedmine/contents/LICENSE?ref=v1.0.0（MIT，git blob be3f5c0e3fc7e6b0e7c9dddd9db313ab15bfa62b，sha256 fc84421fcf968a696680dacf66ad53db769f699f557690127c5ccb3f6358cfdb）；若最终仍改用 EduKTM，则归档 bigdata-ustc/EduKTM v0.0.10 LICENSE（Apache-2.0，blob 76a733d57809da6807b0f56932a4f65bdf41b06e，sha256 59f13c04f0e6414eaffd3371a20ecdd4d4509084bd59279f62ca3c0f7953afbb） |
| `torch` | >=2.3,<3.0（uv.lock 未收录） | BSD-3-Clause | backend/requirements-offline.txt | 已登记（原文待归档） | TODO：离线 venv 内 torch-*.dist-info/licenses/（wheel 体积大，只归档 LICENSE 与 NOTICE）；上游 LICENSE sha256 bd018feef8825e88181c84eb7e3aa4eafb8f08a20d9fd6ef948569610c4a3e43 |
