"""Scaffold a new business module from ``app/modules/_template``.

Usage:
    uv run python -m scripts.new_module question_bank
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
TEXT_SUFFIXES = {".py", ".md", ".json", ".txt", ".toml", ".yaml", ".yml"}
SKIP_DIRS = {"__pycache__", ".pytest_cache"}


def _default_backend_root() -> Path:
    return Path(__file__).resolve().parents[1]


def scaffold(name: str, *, backend_root: Path | None = None) -> Path:
    """Copy the template and return the new module directory."""

    if not MODULE_NAME_RE.match(name):
        raise ValueError(
            f"模块名 {name!r} 非法：必须匹配 {MODULE_NAME_RE.pattern}（snake_case）"
        )
    if name.startswith("_"):
        raise ValueError("模块名不能以下划线开头（_ 前缀保留给脚手架）")

    root = backend_root or _default_backend_root()
    modules_dir = root / "app" / "modules"
    template_dir = modules_dir / "_template"
    target_dir = modules_dir / name
    if not template_dir.is_dir():
        raise FileNotFoundError(f"模板目录不存在: {template_dir}")
    if target_dir.exists():
        raise FileExistsError(f"模块目录已存在: {target_dir}")

    def ignore(_directory: str, names: list[str]) -> set[str]:
        return {item for item in names if item in SKIP_DIRS}

    shutil.copytree(template_dir, target_dir, ignore=ignore)
    for path in target_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8")
        path.write_text(
            text.replace("__MODULE_NAME__", name),
            encoding="utf-8",
        )
    return target_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="从 _template 创建一个自包含业务模块",
    )
    parser.add_argument("name", help="snake_case 模块名，例如 question_bank")
    parser.add_argument(
        "--backend-root",
        type=Path,
        default=None,
        help="backend 根目录（默认按脚本位置推断）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        target = scaffold(args.name, backend_root=args.backend_root)
    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"已创建模块: {target}")
    print()
    print("下一步（三步走）：")
    print(f"  1. 编辑 {target / 'contracts.py'}，定义对其他模块公开的 ABC/dataclass")
    print(f"  2. 编辑 {target / 'api.py'} / {target / 'module.py'}，实现路由和 startup 注册")
    print("  3. 在 backend/ 执行：")
    print("       uv run pytest -q")
    print("       uv run python -m scripts.check_boundaries")
    print()
    print(f"模块将自动挂载到 /api/v1/{args.name}，无需改 kernel。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())