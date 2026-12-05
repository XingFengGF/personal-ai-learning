"""隔离证明：生产代码不得 import torch / fsrs / offline，离线依赖只存在于离线 venv。

三种证据，互相独立（任何一条单独失效都能被发现）：

1. **AST 扫描** ``app/`` + ``migrations/`` + ``alembic/`` + ``scripts/`` 下的
   ``*.py`` —— 不靠 grep（``"fsrs"`` 出现在注释/日志文本里会骗过 grep，而 AST
   只看真实 import 语句）；同时扫描**动态导入**
   （``importlib.import_module("torch")`` / ``__import__("torch")``），
   字面量参数一样会被 AST 抓到，避免"用 importlib 绕过静态扫描"。
   ``migrations`` / ``alembic`` / ``scripts`` 也在生产镜像里（容器入口跑
   ``alembic upgrade head``），所以一并扫描；``offline`` 作为**根模块**被禁止，
   防止 ``from offline.fsrs...`` 把 PoC 接回生产代码。
2. **依赖文件扫描** —— ``pyproject.toml`` / ``uv.lock`` 里不得出现 ``torch`` /
   ``fsrs``；``Dockerfile`` 不得引用 ``requirements-offline.txt``（生产镜像
   的安装入口是 ``uv sync --frozen --no-dev``，只认 pyproject+lock）；
   ``.dockerignore`` 必须排除 ``offline/`` 与 ``requirements-*.txt``，
   这样 Dockerfile 的 ``COPY . .`` 不会把离线代码/清单带进镜像。
3. **离线清单存在且声明了依赖** —— ``requirements-offline.txt`` 必须**真实**
   声明 ``fsrs`` 与 ``torch``（逐行解析依赖名，忽略注释/空行/``-r`` 选项；
   只为说明而写在注释里的名字不算声明），否则"隔离"就变成了"其实没装、
   也没写清楚"。

CLI：``python -m offline.fsrs.cli --check-isolation``；测试：
``tests/offline/test_fsrs_poc.py::test_isolation_*``。
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Iterable, Sequence

__all__ = [
    "FORBIDDEN_IMPORT_ROOTS",
    "OFFLINE_REQUIREMENTS",
    "PRODUCTION_SCAN_ROOTS",
    "ImportViolation",
    "isolation_report",
    "parse_requirement_names",
    "scan_app_imports",
    "scan_dependency_files",
    "scan_imports",
]

#: 生产链路禁止出现的 import 根模块（项目书 1.2 / 13.3 / 1831–1835）。
#: ``offline`` 也在名单里：离线 PoC 只允许被离线脚本/测试 import，
#: 生产代码或迁移里出现 ``from offline...`` 就说明隔离被打破。
FORBIDDEN_IMPORT_ROOTS: Final[tuple[str, ...]] = (
    "torch",
    "fsrs",
    "fsrs_optimizer",
    "tensorflow",
    "onnxruntime",
    "offline",
)

#: 生产镜像内会执行的 Python 根目录（容器入口是 ``alembic upgrade head``）。
PRODUCTION_SCAN_ROOTS: Final[tuple[str, ...]] = (
    "app",
    "migrations",
    "alembic",
    "scripts",
)

OFFLINE_REQUIREMENTS: Final[str] = "requirements-offline.txt"

#: 镜像里必须被 ``.dockerignore`` 挡住的离线产物（Dockerfile 用 ``COPY . .``）。
DOCKERIGNORE_REQUIRED: Final[tuple[str, ...]] = ("offline", "requirements-*.txt")

#: PEP 508 requirement 的包名部分：字母数字开头，后面允许 ``.`` / ``_`` / ``-``。
_REQUIREMENT_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")


@dataclass(frozen=True, slots=True)
class ImportViolation:
    path: str
    line: int
    module: str
    kind: str = "import"

    def render(self) -> str:
        if self.kind == "dynamic":
            return (
                f"{self.path}:{self.line}: 禁止动态导入 {self.module!r}"
                "（只允许 backend/offline/**）"
            )
        return f"{self.path}:{self.line}: 禁止导入 {self.module!r}（只允许 backend/offline/**）"


def _imported_roots(tree: ast.AST) -> Iterable[tuple[str, int]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # 相对 import 不可能是 torch/fsrs
                continue
            yield node.module or "", node.lineno


def _dynamic_imports(tree: ast.AST) -> Iterable[tuple[str, int]]:
    """``importlib.import_module("x")`` / ``__import__("x")`` 的字符串字面量。"""

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            name = func.id
        elif isinstance(func, ast.Attribute):
            name = func.attr
        else:
            continue
        if name not in ("__import__", "import_module"):
            continue
        if not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            yield first.value, first.lineno


def _matches(module: str) -> bool:
    root = module.split(".")[0]
    return root in FORBIDDEN_IMPORT_ROOTS


def _scan_paths(roots: Iterable[Path]) -> dict[str, object]:
    """扫描一个或多个根目录下的 ``*.py``（静态 + 动态 import）。"""

    normalized = [root for root in roots if root.is_dir()]
    files_by_root = {
        str(root): sorted(path for path in root.rglob("*.py") if path.is_file())
        for root in normalized
    }
    files = sorted({path for paths in files_by_root.values() for path in paths})

    violations: list[ImportViolation] = []
    syntax_errors: list[dict[str, object]] = []
    for path in files:
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:  # pragma: no cover - 仓库全 UTF-8
            syntax_errors.append({"path": str(path), "error": f"不是 UTF-8: {exc}"})
            continue
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            syntax_errors.append({"path": str(path), "error": f"语法错误: {exc.msg}"})
            continue
        for module, line in _imported_roots(tree):
            if _matches(module):
                violations.append(
                    ImportViolation(path=str(path), line=line, module=module)
                )
        for module, line in _dynamic_imports(tree):
            if _matches(module):
                violations.append(
                    ImportViolation(
                        path=str(path), line=line, module=module, kind="dynamic"
                    )
                )

    return {
        "ok": not violations and not syntax_errors,
        "roots": [str(root) for root in normalized],
        "files_checked": len(files),
        "by_root": {path: len(paths) for path, paths in files_by_root.items()},
        "violations": [item.render() for item in violations],
        "syntax_errors": syntax_errors,
    }


def scan_app_imports(app_dir: str | Path) -> dict[str, object]:
    """扫描单个根目录（保留给测试/外部脚本的单目录入口）。"""

    return _scan_paths([Path(app_dir)])


def scan_imports(
    backend_root: str | Path,
    roots: Sequence[str] = PRODUCTION_SCAN_ROOTS,
) -> dict[str, object]:
    """扫描生产镜像内会执行的所有 Python 根目录（默认 ``PRODUCTION_SCAN_ROOTS``）。"""

    base = Path(backend_root)
    return _scan_paths([base / name for name in roots])


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # pragma: no cover - 防御
        return path.read_text(encoding="utf-8", errors="replace")


def _dependency_token_hits(path: Path) -> list[int]:
    hits: list[int] = []
    for lineno, line in enumerate(_read_text(path).splitlines(), start=1):
        lowered = line.lower()
        if "torch" in lowered or "fsrs" in lowered:
            hits.append(lineno)
    return hits


def _strip_requirement_comment(line: str) -> str:
    """PEP 508 允许 URL 里带 ``#``；只有空白后的 ``#`` 才是行尾注释。"""

    for index, char in enumerate(line):
        if char == "#" and (index == 0 or line[index - 1] in " \t"):
            return line[:index]
    return line


def parse_requirement_names(path: str | Path) -> list[tuple[int, str]]:
    """逐行解析 requirements 文件里的**真实依赖名**，返回 ``(行号, 小写包名)``。

    忽略空行、注释行、行尾注释与 pip 选项行（``-r`` / ``-c`` / ``--index-url``
    等）。只认每行开头的包名，避免"注释里写着 torch"被当成已声明。
    """

    names: list[tuple[int, str]] = []
    for lineno, raw in enumerate(_read_text(Path(path)).splitlines(), start=1):
        line = _strip_requirement_comment(raw).strip()
        if not line or line.startswith("-"):
            continue
        match = _REQUIREMENT_NAME.match(line)
        if match:
            names.append((lineno, match.group(1).lower()))
    return names


def _requirement_lines(names: Sequence[tuple[int, str]]) -> dict[str, int]:
    """包名 → 首次出现的行号（同名重复声明取第一次）。"""

    found: dict[str, int] = {}
    for lineno, name in names:
        found.setdefault(name, lineno)
    return found


def _dockerignore_patterns(path: Path) -> set[str]:
    patterns: set[str] = set()
    for raw in _read_text(path).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        patterns.add(line.rstrip("/"))
    return patterns


def scan_dependency_files(backend_root: str | Path) -> dict[str, object]:
    """检查生产依赖清单与镜像构建文件。"""

    root = Path(backend_root)
    checks: list[dict[str, object]] = []

    for name in ("pyproject.toml", "uv.lock"):
        target = root / name
        if not target.is_file():
            checks.append({"name": f"{name}:exists", "ok": False, "detail": "文件不存在"})
            continue
        hits = _dependency_token_hits(target)
        checks.append(
            {
                "name": f"{name}:no-torch-fsrs",
                "ok": not hits,
                "detail": "干净" if not hits else f"第 {hits[:10]} 行出现 torch/fsrs",
            }
        )

    dockerfile = root / "Dockerfile"
    if dockerfile.is_file():
        text = _read_text(dockerfile)
        referenced = OFFLINE_REQUIREMENTS in text
        checks.append(
            {
                "name": "Dockerfile:no-offline-requirements",
                "ok": not referenced,
                "detail": (
                    "未引用 requirements-offline.txt（生产镜像只跑 uv sync --frozen --no-dev）"
                    if not referenced
                    else "Dockerfile 引用了离线依赖清单，生产镜像会被装上 torch"
                ),
            }
        )
    else:  # pragma: no cover - 本仓库一定有 Dockerfile
        checks.append({"name": "Dockerfile:exists", "ok": False, "detail": "文件不存在"})

    # Dockerfile 用 ``COPY . .``；离线代码/清单只能靠 .dockerignore 挡住。
    dockerignore = root / ".dockerignore"
    if dockerignore.is_file():
        patterns = _dockerignore_patterns(dockerignore)
        missing = [pattern for pattern in DOCKERIGNORE_REQUIRED if pattern not in patterns]
        checks.append(
            {
                "name": "dockerignore:excludes-offline",
                "ok": not missing,
                "detail": (
                    "已排除 offline/ 与 requirements-*.txt（COPY . . 不会带进镜像）"
                    if not missing
                    else f"缺少排除规则：{missing}"
                ),
            }
        )
    else:  # pragma: no cover - 本仓库一定有 .dockerignore
        checks.append(
            {"name": "dockerignore:exists", "ok": False, "detail": ".dockerignore 不存在"}
        )

    requirements = root / OFFLINE_REQUIREMENTS
    if requirements.is_file():
        parsed = parse_requirement_names(requirements)
        found = _requirement_lines(parsed)
        has_fsrs = "fsrs" in found
        has_torch = "torch" in found
        declared = "，".join(
            f"{name} 在第 {found[name]} 行" for name in ("fsrs", "torch") if name in found
        )
        checks.append(
            {
                "name": "requirements-offline:declares-fsrs-torch",
                "ok": has_fsrs and has_torch,
                "detail": (
                    f"已按真实依赖行声明：{declared}"
                    if has_fsrs and has_torch
                    else (
                        f"逐行解析 {len(parsed)} 条依赖，注释/空行不计；"
                        f"fsrs={'已声明' if has_fsrs else '未声明'}，"
                        f"torch={'已声明' if has_torch else '未声明'}"
                    )
                ),
            }
        )
    else:
        checks.append(
            {
                "name": "requirements-offline:exists",
                "ok": False,
                "detail": f"{OFFLINE_REQUIREMENTS} 不存在",
            }
        )

    return {"ok": all(check["ok"] for check in checks), "checks": checks}


def isolation_report(backend_root: str | Path) -> dict[str, object]:
    """合并 AST + 依赖文件的完整隔离报告。"""

    root = Path(backend_root)
    imports = scan_imports(root)
    deps = scan_dependency_files(root)
    return {
        "ok": bool(imports["ok"]) and bool(deps["ok"]),
        "imports": imports,
        "dependency_files": deps,
    }