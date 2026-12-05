"""Backup / restore helper for the personal AI learning system (P0-14).

Why a script and not a cron one-liner
-------------------------------------
``VACUUM INTO`` is the only SQLite operation that produces a **consistent**
snapshot of a live database without stopping the writer, and it is the step
people get wrong (a plain ``cp`` of a ``-wal`` database can lose the tail). This
script therefore owns the whole operator loop:

``run``      create one snapshot (SQLite: ``VACUUM INTO``, fallback ``cp``;
             PostgreSQL: ``pg_dump -Fc`` when the binary exists), verify it,
             rotate to the newest ``--keep`` files, write the state file that
             feeds ``platform_backup_last_success_timestamp_seconds``.
``list``     show the retained snapshots (newest first) with size/integrity age.
``verify``   re-run ``PRAGMA integrity_check`` (or ``pg_restore --list``).
``restore``  copy one snapshot over the target — ``--dry-run`` (default) only
             prints and verifies the plan, so a drill never destroys data.

Delivery extras (opt-in; **default behaviour is byte-for-byte unchanged**):

``run --encrypt``       also write an encrypted copy next to the snapshot —
                        ``age -r <recipient>`` when the ``age`` binary exists and
                        a recipient is configured (``--age-recipient`` or
                        ``APP_BACKUP_AGE_RECIPIENT``), otherwise
                        ``gpg --symmetric`` (AES256) whose passphrase is read from
                        ``APP_BACKUP_PASSPHRASE`` **via stdin, never argv**.
                        Output: ``<snapshot>.age`` / ``<snapshot>.gpg``.
                        The plaintext snapshot is kept because it is the restore
                        source; the ciphertext is what may leave the host.
``run --target-dir``    copy the snapshot (and its ciphertext, if any) to a second
                        directory, e.g. a mounted off-site volume. Rotation only
                        counts plaintext snapshots, and deleting a snapshot also
                        deletes its ``.age`` / ``.gpg`` sibling, so encrypted
                        copies cannot accumulate forever.

Exit code 0 means "the whole requested operation succeeded"; any failure prints
``backup failed: ...`` on stderr and exits 1, which is what the systemd unit and
the runbook treat as an alert.

Usage::

    cd backend
    uv run python -m scripts.backup run                    # daily snapshot
    uv run python -m scripts.backup run --encrypt --target-dir /mnt/offsite
    uv run python -m scripts.backup list
    uv run python -m scripts.backup verify backups/x.db
    uv run python -m scripts.backup restore --from backups/x.db --to dev.db --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

#: Default retention (project book 16.4: two weeks of daily snapshots).
DEFAULT_KEEP = 14
#: Filename pattern of one SQLite snapshot.
SNAPSHOT_GLOB = "*.db"
#: Suffixes a snapshot may carry (``.dump`` = PostgreSQL custom format).
SNAPSHOT_SUFFIXES = frozenset({".db", ".dump"})
#: Encrypted siblings (``--encrypt``); never counted as snapshots, always rotated
#: together with the snapshot they belong to.
ENCRYPTED_SUFFIXES = (".age", ".gpg")
#: Environment variable holding the gpg symmetric passphrase. A passphrase in
#: argv would leak through ``ps``/shell history, so it is only ever read here and
#: written to gpg's stdin.
PASSPHRASE_ENV = "APP_BACKUP_PASSPHRASE"
#: Environment variable holding an age recipient (``age1...``). Public key only.
AGE_RECIPIENT_ENV = "APP_BACKUP_AGE_RECIPIENT"
#: State file name; the metrics collector reads it when ``APP_BACKUP_STATE_FILE``
#: points at it (see ``app/modules/platform/metrics.py``).
STATE_FILE_NAME = ".last_backup.json"

_SQLITE_PREFIXES = ("sqlite+aiosqlite:///", "sqlite+aiosqlite://", "sqlite:///", "sqlite://")


class BackupError(RuntimeError):
    """Raised for an operator-actionable failure (bad path, no binary, ...)."""


@dataclass(slots=True)
class BackupResult:
    """Outcome of one ``run`` (JSON-serialisable through :meth:`to_dict`)."""

    path: str
    source: str
    size_bytes: int
    integrity: str
    kept: int = 0
    removed: list[str] = field(default_factory=list)
    method: str = "vacuum_into"
    created_at: str = ""
    #: ``--encrypt`` only: path of the ciphertext and which tool produced it.
    encrypted: str = ""
    encryption_method: str = ""
    #: ``--target-dir`` only: where the snapshot (and ciphertext) was copied.
    target_copies: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "path": self.path,
            "source": self.source,
            "size_bytes": self.size_bytes,
            "integrity": self.integrity,
            "kept": self.kept,
            "removed": list(self.removed),
            "method": self.method,
            "created_at": self.created_at,
        }
        # Only surface the opt-in extras when they were actually requested, so the
        # default JSON stays exactly what operators and the metrics reader expect.
        if self.encrypted:
            payload["encrypted"] = self.encrypted
            payload["encryption"] = self.encryption_method
        if self.target_copies:
            payload["target_copies"] = list(self.target_copies)
        return payload


# ---------------------------------------------------------------------------
# path / url helpers
# ---------------------------------------------------------------------------
def default_backup_dir() -> Path:
    """``backend/backups`` unless ``APP_BACKUP_DIR`` overrides it."""

    override = os.environ.get("APP_BACKUP_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[1] / "backups"


def default_database_url() -> str:
    return os.environ.get("APP_DATABASE_URL", "").strip() or "sqlite+aiosqlite:///./dev.db"


def resolve_sqlite_path(url: str) -> Path:
    """Turn a SQLAlchemy SQLite URL into a filesystem path.

    Handles the three shapes people actually write: ``sqlite:///rel.db``,
    ``sqlite:////abs/path.db`` (four slashes = absolute on POSIX) and
    ``sqlite+aiosqlite:///C:/x.db`` on Windows.
    """

    text = url.strip()
    if ":memory:" in text:
        raise BackupError("内存数据库没有可备份的磁盘文件（:memory:）")
    for prefix in _SQLITE_PREFIXES:
        if text.startswith(prefix):
            remainder = text[len(prefix) :]
            break
    else:
        raise BackupError(f"不是 SQLite URL：{url!r}")
    if not remainder:
        raise BackupError(f"SQLite URL 缺少文件路径：{url!r}")
    # ``sqlite:////abs`` leaves a leading slash that is the POSIX root.
    if remainder.startswith("/") and not remainder.startswith("//"):
        candidate = Path(remainder)
    else:
        candidate = Path(remainder.lstrip("/"))
    return candidate.expanduser()


def is_postgres_url(url: str) -> bool:
    lowered = url.strip().lower()
    return lowered.startswith(("postgresql", "postgres+"))


def snapshot_name(moment: datetime | None = None) -> str:
    """``learning-YYYYmmddTHHMMSSZ.db`` (UTC, sortable, filename-safe)."""

    current = (moment or datetime.now(UTC)).astimezone(UTC)
    return f"learning-{current.strftime('%Y%m%dT%H%M%SZ')}.db"


# ---------------------------------------------------------------------------
# create / verify / rotate
# ---------------------------------------------------------------------------
def _vacuum_into(source: Path, target: Path) -> None:
    connection = sqlite3.connect(str(source))
    try:
        connection.execute("VACUUM INTO ?", (str(target),))
    finally:
        connection.close()


def _copy_file(source: Path, target: Path) -> None:
    shutil.copy2(source, target)


def _pg_dump(dsn: str, target: Path) -> None:
    binary = shutil.which("pg_dump")
    if binary is None:
        raise BackupError(
            "PostgreSQL 备份需要 pg_dump（未在 PATH 中找到）；"
            "请安装 postgresql-client 或用 docker compose exec postgres pg_dump"
        )
    result = subprocess.run(  # noqa: S603 - fixed binary, operator-provided dsn
        [binary, "--format=custom", f"--file={target}", dsn],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise BackupError(f"pg_dump 失败（exit={result.returncode}）：{result.stderr.strip()}")


def verify_backup(path: Path) -> dict[str, Any]:
    """Verify one snapshot and return a small report (raises on failure)."""

    if not path.is_file():
        raise BackupError(f"备份文件不存在：{path}")
    size = path.stat().st_size
    if size == 0:
        raise BackupError(f"备份文件为空：{path}")
    if path.suffix == ".dump":
        binary = shutil.which("pg_restore")
        if binary is None:
            return {"path": str(path), "size_bytes": size, "integrity": "unverified"}
        result = subprocess.run(  # noqa: S603 - fixed binary
            [binary, "--list", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise BackupError(f"pg_restore --list 失败：{result.stderr.strip()}")
        return {"path": str(path), "size_bytes": size, "integrity": "ok"}

    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = connection.execute("PRAGMA integrity_check").fetchone()
            tables = connection.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()
        finally:
            connection.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"备份不是可读的 SQLite 文件：{path}（{exc}）") from exc
    integrity = str(row[0]) if row else "unknown"
    if integrity.lower() != "ok":
        raise BackupError(f"integrity_check 未通过：{path} -> {integrity}")
    return {
        "path": str(path),
        "size_bytes": size,
        "integrity": integrity,
        "table_count": int(tables[0]) if tables else 0,
    }


def iter_snapshots(directory: Path) -> list[Path]:
    """Every regular snapshot file (``.db`` SQLite or ``.dump`` PostgreSQL)."""

    if not directory.is_dir():
        return []
    return [
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix in SNAPSHOT_SUFFIXES
    ]


def rotate(
    backup_dir: Path,
    keep: int = DEFAULT_KEEP,
    *,
    protect: Path | None = None,
) -> list[Path]:
    """Delete all but the newest ``keep`` snapshots; return what was removed."""

    if keep < 1:
        raise BackupError("--keep 必须 >= 1")
    candidates = sorted(
        iter_snapshots(backup_dir),
        key=lambda item: (item.stat().st_mtime, item.name),
        reverse=True,
    )
    keep_paths = candidates[:keep]
    if protect is not None and protect not in keep_paths:
        keep_paths = [*keep_paths[: max(0, keep - 1)], protect]
    keep_set = {path.resolve() for path in keep_paths}
    removed: list[Path] = []
    for path in candidates:
        if path.resolve() in keep_set:
            continue
        path.unlink()
        removed.append(path)
        # Retire the ciphertext together with its snapshot: ``--encrypt`` would
        # otherwise leave one .age/.gpg per day forever (they are not snapshots,
        # so the keep-count above never sees them).
        for suffix in ENCRYPTED_SUFFIXES:
            sibling = path.with_name(path.name + suffix)
            if sibling.is_file():
                sibling.unlink()
    return removed


def write_state_file(
    state_file: Path,
    *,
    result: BackupResult,
    kept: int,
    moment: datetime | None = None,
) -> Path:
    """Write the small JSON state file the metrics endpoint reads."""

    created = moment or datetime.now(UTC)
    payload = {
        "last_success_at_epoch": created.timestamp(),
        "last_success_at": created.astimezone(UTC).isoformat(),
        "last_backup_path": result.path,
        "kept": kept,
        "size_bytes": result.size_bytes,
        "integrity": result.integrity,
        "method": result.method,
    }
    # Keep the default state file identical; advertise the extras only when used.
    if result.encrypted:
        payload["encrypted"] = result.encrypted
        payload["encryption"] = result.encryption_method
    if result.target_copies:
        payload["target_copies"] = list(result.target_copies)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_file.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(state_file)
    return state_file


def _gpg_passphrase() -> str:
    """Read the symmetric passphrase from the environment (never from argv)."""

    value = os.environ.get(PASSPHRASE_ENV, "")
    if not value:
        raise BackupError(
            f"--encrypt 走 gpg 对称加密时需要环境变量 {PASSPHRASE_ENV}"
            "（口令放环境变量，不要写进命令行或仓库）"
        )
    return value


def encrypt_snapshot(path: Path, *, recipient: str | None = None) -> tuple[Path, str]:
    """Encrypt one snapshot next to itself; return ``(ciphertext, method)``.

    Choice order matches the delivery policy:
    ``age`` when the binary exists **and** a recipient is known
    (``--age-recipient`` or ``APP_BACKUP_AGE_RECIPIENT``); otherwise
    ``gpg --symmetric`` (AES256). The plaintext snapshot is **not** removed: it is
    the source ``restore`` reads, while the ciphertext is the artefact that may
    leave the host. Neither the recipient's private key nor the passphrase is
    ever logged.
    """

    if not path.is_file() or path.stat().st_size == 0:
        raise BackupError(f"没有可加密的快照：{path}")

    age_binary = shutil.which("age")
    configured_recipient = (os.environ.get(AGE_RECIPIENT_ENV, "") or "").strip()
    age_recipient = (recipient or configured_recipient).strip()
    if age_binary and age_recipient:
        output = path.with_name(path.name + ".age")
        result = subprocess.run(  # noqa: S603 - fixed binary, operator-provided recipient
            [age_binary, "--encrypt", "--recipient", age_recipient, "--output", str(output), str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise BackupError(f"age 加密失败（exit={result.returncode}）：{result.stderr.strip()}")
        if not output.is_file() or output.stat().st_size == 0:
            raise BackupError(f"age 未产出密文：{output}")
        return output, "age"

    gpg_binary = shutil.which("gpg")
    if gpg_binary is None:
        raise BackupError(
            "--encrypt 需要 age 或 gpg，两者都不在 PATH："
            "先 apt install age / gnupg，或去掉 --encrypt"
        )
    passphrase = _gpg_passphrase()  # noqa: F841 - only used as stdin below
    output = path.with_name(path.name + ".gpg")
    result = subprocess.run(  # noqa: S603 - fixed binary, passphrase via stdin
        [
            gpg_binary,
            "--batch",
            "--yes",
            "--quiet",
            "--symmetric",
            "--cipher-algo",
            "AES256",
            "--pinentry-mode",
            "loopback",
            "--passphrase-fd",
            "0",
            "--output",
            str(output),
            str(path),
        ],
        input=passphrase.encode("utf-8"),
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise BackupError(f"gpg 加密失败（exit={result.returncode}）：{detail}")
    if not output.is_file() or output.stat().st_size == 0:
        raise BackupError(f"gpg 未产出密文：{output}")
    return output, "gpg"


def copy_snapshots_to_target(paths: list[Path], target_dir: Path | str) -> list[Path]:
    """Copy artefacts to ``target_dir`` (e.g. an off-site mount); return copies.

    ``--target-dir`` is deliberately dumb: it never deletes, never rewrites the
    source, and skips a file that already lives in that directory (so
    ``--backup-dir`` == ``--target-dir`` is a no-op instead of ``SameFileError``).
    """

    directory = Path(target_dir).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    copies: list[Path] = []
    for path in paths:
        if path.parent.resolve() == directory.resolve():
            continue
        destination = directory / path.name
        shutil.copy2(path, destination)
        copies.append(destination)
    return copies


def create_backup(
    *,
    database_url: str | None = None,
    backup_dir: Path | str | None = None,
    keep: int = DEFAULT_KEEP,
    now: datetime | None = None,
    state_file: Path | str | None = None,
    fallback_copy: bool = True,
    encrypt: bool = False,
    age_recipient: str | None = None,
    target_dir: Path | str | None = None,
) -> BackupResult:
    """Create, verify, rotate and record one snapshot of the configured database.

    ``encrypt`` / ``target_dir`` are opt-in delivery extras: with both omitted the
    function behaves exactly as before (same file, same rotation, same state file
    and same :meth:`BackupResult.to_dict` keys).
    """

    url = (database_url or default_database_url()).strip()
    directory = Path(backup_dir).expanduser() if backup_dir else default_backup_dir()
    directory.mkdir(parents=True, exist_ok=True)
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    target = directory / snapshot_name(moment)
    if target.exists():  # same-second re-run: never overwrite a good snapshot
        stem = target.stem
        suffix = target.suffix
        counter = 1
        while target.exists():
            target = directory / f"{stem}-{counter}{suffix}"
            counter += 1

    method = "vacuum_into"
    if is_postgres_url(url):
        target = target.with_suffix(".dump")
        _pg_dump(url.replace("+asyncpg", "").replace("+psycopg", ""), target)
        method = "pg_dump"
        source_text = "postgresql"
    else:
        source = resolve_sqlite_path(url)
        if not source.is_file():
            raise BackupError(f"数据库文件不存在，无法备份：{source}")
        try:
            _vacuum_into(source, target)
        except sqlite3.Error as exc:
            if not fallback_copy:
                raise BackupError(f"VACUUM INTO 失败：{exc}") from exc
            # Old SQLite builds (<3.27) have no VACUUM INTO; a cold copy is the
            # documented fallback, and the integrity check still runs.
            _vacuum_into_cleanup(target)
            _copy_file(source, target)
            method = "copy"
        source_text = str(source)

    report = verify_backup(target)

    # Opt-in delivery extras. Order matters: encrypt **before** rotate, so a
    # failed encryption never shrinks the retention set it was supposed to
    # extend; rotate only counts plaintext snapshots (ciphertext is retired with
    # its snapshot); copy last, so the off-site copy is of the final artefacts.
    encrypted: Path | None = None
    encryption_method = ""
    if encrypt:
        encrypted, encryption_method = encrypt_snapshot(target, recipient=age_recipient)

    removed = rotate(directory, keep, protect=target)
    kept = len(iter_snapshots(directory))

    copies: list[Path] = []
    if target_dir:
        artefacts = [target, *([encrypted] if encrypted is not None else [])]
        copies = copy_snapshots_to_target(artefacts, target_dir)

    result = BackupResult(
        path=str(target),
        source=source_text,
        size_bytes=int(report["size_bytes"]),
        integrity=str(report["integrity"]),
        kept=kept,
        removed=[str(path) for path in removed],
        method=method,
        created_at=moment.isoformat(),
        encrypted=str(encrypted) if encrypted is not None else "",
        encryption_method=encryption_method,
        target_copies=[str(path) for path in copies],
    )
    state = (
        Path(state_file).expanduser()
        if state_file
        else directory / STATE_FILE_NAME
    )
    write_state_file(state, result=result, kept=kept, moment=moment)
    return result


def _vacuum_into_cleanup(target: Path) -> None:
    """Remove a half-written target before the copy fallback reuses the path."""

    if target.exists():
        target.unlink()


# ---------------------------------------------------------------------------
# restore
# ---------------------------------------------------------------------------
def restore_backup(
    *,
    source: Path | str,
    target: Path | str,
    dry_run: bool = True,
    keep_safety_copy: bool = True,
) -> dict[str, Any]:
    """Restore ``source`` over ``target``.

    ``dry_run=True`` (the default, and what the runbook drills use) verifies the
    snapshot, resolves the absolute paths and returns the exact plan **without
    touching the filesystem**. A real restore keeps a timestamped safety copy of
    the current target unless ``keep_safety_copy=False``.
    """

    source_path = Path(source).expanduser().resolve()
    target_path = Path(target).expanduser().resolve()
    report = verify_backup(source_path)
    plan = {
        "dry_run": bool(dry_run),
        "source": str(source_path),
        "target": str(target_path),
        "source_size_bytes": report["size_bytes"],
        "integrity": report["integrity"],
        "safety_copy": None,
        "written": False,
        "restore_steps": [
            "1. 停止 backend / worker（`systemctl stop personal-ai-backend personal-ai-worker`）",
            f"2. 备份现库：`cp {target_path} {target_path}.pre-restore-<UTC>`",
            f"3. 覆盖：`cp {source_path} {target_path}`",
            "4. 删除 -wal / -shm 残留（若存在）",
            "5. 启动服务：`systemctl start personal-ai-backend personal-ai-worker`",
            "6. 冒烟：`GET /api/v1/health` 为 ok、`GET /api/v1/platform/metrics` 有 db_up 1",
        ],
    }
    if dry_run:
        return plan
    if not target_path.parent.is_dir():
        raise BackupError(f"目标目录不存在：{target_path.parent}")
    if target_path.exists() and keep_safety_copy:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        safety = target_path.with_name(f"{target_path.name}.pre-restore-{stamp}")
        shutil.copy2(target_path, safety)
        plan["safety_copy"] = str(safety)
    if source_path.suffix == ".dump":  # pragma: no cover - needs pg_restore
        binary = shutil.which("pg_restore")
        if binary is None:
            raise BackupError("恢复 .dump 需要 pg_restore（未在 PATH 中找到）")
        result = subprocess.run(  # noqa: S603 - fixed binary
            [binary, "--clean", "--if-exists", f"--dbname={target_path}", str(source_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise BackupError(f"pg_restore 失败：{result.stderr.strip()}")
    else:
        for stale in (target_path.with_suffix(target_path.suffix + "-wal"), target_path.with_suffix(target_path.suffix + "-shm")):
            if stale.exists():
                stale.unlink()
        shutil.copy2(source_path, target_path)
    # Verify the restored file rather than trusting the copy.
    if source_path.suffix != ".dump":
        verify_backup(target_path)
    plan["written"] = True
    return plan


def list_snapshots(backup_dir: Path | str | None = None) -> list[dict[str, Any]]:
    directory = Path(backup_dir).expanduser() if backup_dir else default_backup_dir()
    if not directory.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(
        iter_snapshots(directory),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    ):
        stat = path.stat()
        rows.append(
            {
                "path": str(path),
                "size_bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
            }
        )
    return rows


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripts.backup",
        description="SQLite/PostgreSQL 备份、校验、轮转与恢复演练（项目书 16.4）",
    )
    parser.add_argument("--backup-dir", default=None, help="备份目录（默认 backend/backups）")
    parser.add_argument(
        "--database-url",
        default=None,
        help="覆盖 APP_DATABASE_URL（SQLite 或 PostgreSQL）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="创建一份快照并轮转")
    run.add_argument("--keep", type=int, default=DEFAULT_KEEP, help="保留份数（默认 14）")
    run.add_argument("--state-file", default=None, help="指标状态文件路径")
    run.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    run.add_argument(
        "--encrypt",
        action="store_true",
        help=(
            "额外产出加密副本（<快照>.age / <快照>.gpg）：有 age 且配置了收件人时用 age，"
            f"否则 gpg --symmetric（口令读环境变量 {PASSPHRASE_ENV}，不走命令行）"
        ),
    )
    run.add_argument(
        "--age-recipient",
        default=None,
        help=f"age 收件人（公钥）；缺省读环境变量 {AGE_RECIPIENT_ENV}",
    )
    run.add_argument(
        "--target-dir",
        default=None,
        help="把快照（及密文）额外复制到该目录，例如异地挂载点",
    )

    listing = sub.add_parser("list", help="列出保留的快照")
    listing.add_argument("--json", action="store_true", help="以 JSON 输出结果")

    verify = sub.add_parser("verify", help="校验一份快照")
    verify.add_argument("path", help="快照文件路径")

    restore = sub.add_parser("restore", help="从快照恢复（默认 dry-run）")
    restore.add_argument("--from", dest="source", required=True, help="快照文件路径")
    restore.add_argument("--to", dest="target", required=True, help="目标数据库文件路径")
    restore.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="只打印并校验计划（默认开启；真正写入需 --no-dry-run）",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "run":
            result = create_backup(
                database_url=args.database_url,
                backup_dir=args.backup_dir,
                keep=args.keep,
                state_file=args.state_file,
                encrypt=bool(args.encrypt),
                age_recipient=args.age_recipient,
                target_dir=args.target_dir,
            )
            if args.json:
                print(json.dumps(result.to_dict(), ensure_ascii=False))
            else:
                print(f"backup ok: {result.path}")
                print(
                    f"  method={result.method} size={result.size_bytes}B "
                    f"integrity={result.integrity} kept={result.kept} "
                    f"removed={len(result.removed)}"
                )
                if result.encrypted:
                    print(f"  encrypted={result.encrypted} ({result.encryption_method})")
                for copied in result.target_copies:
                    print(f"  copied={copied}")
            return 0
        if args.command == "list":
            rows = list_snapshots(args.backup_dir)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                for row in rows:
                    print(f"{row['modified_at']}  {row['size_bytes']:>10}B  {row['path']}")
                if not rows:
                    print("(no snapshots)")
            return 0
        if args.command == "verify":
            report = verify_backup(Path(args.path))
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.command == "restore":
            plan = restore_backup(
                source=args.source,
                target=args.target,
                dry_run=bool(args.dry_run),
            )
            print(json.dumps(plan, ensure_ascii=False, indent=2))
            return 0
    except BackupError as exc:
        print(f"backup failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI must exit non-zero, not trace
        print(f"backup failed (unexpected): {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())