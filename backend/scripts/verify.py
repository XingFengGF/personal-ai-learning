"""One-shot acceptance runner: tests, boundaries, module load, migrations, seed.

Usage (from ``backend/``)::

    uv run python -m scripts.verify
    uv run python -m scripts.verify --skip-pytest
    uv run python -m scripts.verify --json

Every step is a real command, not a mock:

1. ``verify.pytest``        —— ``pytest -q``（全量单测 + 集成）。
2. ``verify.boundaries``    —— ``scripts.check_boundaries``（架构门禁）。
3. ``verify.module_load``   —— 进程内 ``create_app()`` + 注册器 summary 断言。
4. ``verify.migration``     —— 临时 SQLite 上 ``alembic upgrade head``（不碰 dev.db）。
5. ``verify.seed``          —— 同一临时库上灌 knowledge 公共图谱（幂等）。

退出码：全部通过 0；任一失败 1。失败步骤之后的步骤标记 SKIP（依赖前一步）。
``--json`` 把结构化结果打到 stdout，便于 CI 之外的机器消费。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable

#: Modules that must be discovered on a healthy checkout (``_template`` excluded).
EXPECTED_MODULES = {
    "attempts",
    "example",
    "identity",
    "ingestion",
    "knowledge",
    "planning",
    "platform",
    "questions",
    "tutor",
}


@dataclass
class StepResult:
    name: str
    status: str = "PENDING"  # PASS | FAIL | SKIP
    seconds: float = 0.0
    detail: str = ""
    output: str = ""


@dataclass
class Report:
    steps: list[StepResult] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(step.status == "FAIL" for step in self.steps)

    @property
    def total_seconds(self) -> float:
        return sum(step.seconds for step in self.steps)


def _tail(text: str, limit: int = 1200) -> str:
    """Return the last ``limit`` characters, so failures stay readable."""

    text = text.strip()
    if len(text) <= limit:
        return text
    return "…\n" + text[-limit:]


def _run(
    cmd: list[str],
    *,
    env: dict[str, str] | None = None,
    cwd: Path = BACKEND_ROOT,
    timeout: float = 1800.0,
) -> tuple[int, str]:
    """Run one subprocess and return ``(returncode, combined output)``."""

    merged = os.environ.copy()
    merged.setdefault("PYTHONIOENCODING", "utf-8")
    merged.setdefault("PYTHONUTF8", "1")
    if env:
        merged.update(env)
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            cmd,
            cwd=str(cwd),
            env=merged,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        return 127, f"命令不存在: {cmd[0]}（{exc}）"
    except subprocess.TimeoutExpired as exc:
        return 124, f"命令超时（>{timeout:.0f}s）: {' '.join(cmd)}\n{exc}"
    return completed.returncode, (completed.stdout or "") + (completed.stderr or "")


def step_pytest(result: StepResult) -> None:
    code, output = _run([PYTHON, "-m", "pytest", "-q"])
    result.output = _tail(output, 2000)
    if code == 0:
        result.status = "PASS"
        result.detail = "pytest 全绿"
    else:
        result.status = "FAIL"
        result.detail = f"pytest 退出码 {code}"


def step_boundaries(result: StepResult) -> None:
    code, output = _run([PYTHON, "-m", "scripts.check_boundaries"])
    result.output = _tail(output, 2000)
    if code == 0:
        result.status = "PASS"
        result.detail = output.strip().splitlines()[-1] if output.strip() else "0 违规"
    else:
        result.status = "FAIL"
        result.detail = f"边界门禁退出码 {code}"


def step_module_load(result: StepResult) -> None:
    """Build the app in-process and assert every module is discovered."""

    sys.path.insert(0, str(BACKEND_ROOT))
    try:
        os.environ.setdefault("APP_ENV", "test")
        os.environ.setdefault(
            "APP_DATABASE_URL", f"sqlite+aiosqlite:///{BACKEND_ROOT / '_verify_load.db'}"
        )
        from app.main import create_app  # noqa: PLC0415 - intentionally late

        application = create_app()
        summary = application.state.registry.summary()
        names = {row["name"] for row in summary if row.get("loaded")}
        missing = EXPECTED_MODULES - names
        extra_failed = [row for row in summary if not row.get("loaded")]
        lines = [
            f"{row['name']} v{row['version']} prefix={row['prefix']} "
            f"depends_on={row['depends_on']}"
            for row in summary
        ]
        result.output = _tail("\n".join(lines), 2000)
        if missing:
            result.status = "FAIL"
            result.detail = f"未加载模块：{sorted(missing)}"
        elif extra_failed:
            result.status = "FAIL"
            result.detail = f"模块加载失败：{[row['name'] for row in extra_failed]}"
        elif "_template" in names:
            result.status = "FAIL"
            result.detail = "_template 不应参与自动发现"
        else:
            result.status = "PASS"
            result.detail = f"{len(names)} 个模块加载成功"
    except Exception as exc:  # noqa: BLE001 - a verify failure must not traceback-exit
        result.status = "FAIL"
        result.detail = f"create_app() 抛错：{exc}"
        result.output = _tail(repr(exc), 1200)
    finally:
        try:
            sys.path.remove(str(BACKEND_ROOT))
        except ValueError:
            pass
        Path(BACKEND_ROOT / "_verify_load.db").unlink(missing_ok=True)


def step_migration(result: StepResult, db_path: Path) -> None:
    code, output = _run(
        [PYTHON, "-m", "alembic", "upgrade", "head"],
        env={"APP_DATABASE_URL": f"sqlite+aiosqlite:///{db_path}"},
    )
    if code != 0:
        result.status = "FAIL"
        result.detail = f"alembic upgrade head 退出码 {code}"
        result.output = _tail(output, 2000)
        return

    # Table coverage: the initial revision must create every module table.
    import sqlite3  # noqa: PLC0415 - local, tiny dependency

    try:
        with sqlite3.connect(db_path) as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "select name from sqlite_master where type='table'"
                )
            }
    except sqlite3.Error as exc:
        result.status = "FAIL"
        result.detail = f"读取迁移后的 SQLite 失败：{exc}"
        return

    expected = {
        "users",
        "spaces",
        "space_memberships",
        "learning_spaces",
        "space_invitations",
        "refresh_tokens",
        "attempt_events",
        "user_knowledge_states",
        "user_capability_states",
        "questions",
        "question_versions",
        "knowledge_nodes",
        "knowledge_edges",
        "knowledge_chunks",
        "source_documents",
        "parse_tasks",
        "goals",
        "plans",
        "tasks",
        "agent_tasks",
        "llm_call_logs",
        "config_registry",
        "example_notes",
    }
    missing = expected - tables
    result.output = _tail(output, 800)
    if missing:
        result.status = "FAIL"
        result.detail = f"迁移缺表：{sorted(missing)}"
    else:
        result.status = "PASS"
        result.detail = f"{len(tables)} 张表（含 alembic_version）"


def step_seed(result: StepResult, db_path: Path) -> None:
    code, output = _run(
        [PYTHON, "-m", "app.modules.knowledge.seed"],
        env={
            "APP_DATABASE_URL": f"sqlite+aiosqlite:///{db_path}",
            "APP_ENV": "test",
        },
    )
    result.output = _tail(output, 1200)
    if code == 0:
        result.status = "PASS"
        result.detail = "knowledge seed 幂等写入成功"
    else:
        result.status = "FAIL"
        result.detail = f"seed 退出码 {code}"


def run(*, skip_pytest: bool) -> Report:
    report = Report()
    workdir = Path(tempfile.mkdtemp(prefix="pal-verify-"))
    db_path = workdir / "verify.db"

    steps: list[tuple[str, object]] = []
    if skip_pytest:
        steps.append(("pytest", None))
    else:
        steps.append(("pytest", step_pytest))
    steps.append(("boundaries", step_boundaries))
    steps.append(("module_load", step_module_load))
    steps.append(("migration", lambda r: step_migration(r, db_path)))
    steps.append(("seed", lambda r: step_seed(r, db_path)))

    blocked = False
    for name, runner in steps:
        result = StepResult(name=name)
        report.steps.append(result)
        if blocked:
            result.status = "SKIP"
            result.detail = "前一步失败，跳过"
            continue
        if runner is None:
            result.status = "SKIP"
            result.detail = "--skip-pytest"
            continue
        started = time.perf_counter()
        runner(result)  # type: ignore[operator]
        result.seconds = time.perf_counter() - started
        if result.status == "FAIL":
            blocked = True

    shutil.rmtree(workdir, ignore_errors=True)
    return report


def render(report: Report) -> int:
    icon = {"PASS": "PASS", "FAIL": "FAIL", "SKIP": "SKIP", "PENDING": "...."}
    width = max(len(step.name) for step in report.steps)
    print()
    print("=" * 66)
    print("个人 AI 学习与成长系统 · 后端验收")
    print("=" * 66)
    for step in report.steps:
        print(
            f"[{icon[step.status]:4}] {step.name.ljust(width)}  "
            f"{step.seconds:7.2f}s  {step.detail}"
        )
        if step.status == "FAIL" and step.output:
            for line in step.output.splitlines():
                print(f"        | {line}")
    print("-" * 66)
    failed = sum(1 for step in report.steps if step.status == "FAIL")
    skipped = sum(1 for step in report.steps if step.status == "SKIP")
    print(
        f"总计 {len(report.steps)} 步：通过 {len(report.steps) - failed - skipped}，"
        f"失败 {failed}，跳过 {skipped}，耗时 {report.total_seconds:.2f}s"
    )
    print("=" * 66)
    if failed:
        print("结果：FAIL")
        return 1
    print("结果：PASS")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="后端一条龙验收")
    parser.add_argument(
        "--skip-pytest",
        action="store_true",
        help="跳过 pytest（改单测时省 6 分钟；其余步骤照跑）",
    )
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    report = run(skip_pytest=args.skip_pytest)
    if args.json:
        payload = {
            "ok": not report.failed,
            "total_seconds": round(report.total_seconds, 2),
            "steps": [asdict(step) for step in report.steps],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if report.failed else 0
    return render(report)


if __name__ == "__main__":
    raise SystemExit(main())