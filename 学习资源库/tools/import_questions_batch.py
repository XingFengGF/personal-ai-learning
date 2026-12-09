#!/usr/bin/env python3
"""Batch-import the generated question bank with one login.

Usage:
  set PAL_PASSWORD=***
  python import_questions_batch.py --base-url http://192.168.4.1:8084/api/v1 ^
      --email admin@local.lan --space <space_id> --stage middle --root ..\题库\初中
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

SKIP = {"index.json", "manifest.json"}


class Api:
    def __init__(self, base: str, timeout: float = 300.0):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.token: str | None = None

    def call(self, method: str, path: str, body=None, timeout: float | None = None):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(raw) if raw.strip() else None)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = raw
            return exc.code, payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://192.168.4.1:8084/api/v1")
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", default=os.environ.get("PAL_PASSWORD", ""))
    parser.add_argument("--space", required=True)
    parser.add_argument("--stage", choices=["middle", "college"], required=True)
    parser.add_argument("--root", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="only import first N files")
    args = parser.parse_args()
    if not args.password:
        raise SystemExit("缺少密码：设置 PAL_PASSWORD 或传 --password")

    api = Api(args.base_url)
    status, payload = api.call("POST", "/identity/auth/login",
                               {"email": args.email, "password": args.password}, timeout=30)
    if status != 200:
        raise SystemExit(f"登录失败（{status}）：{payload}")
    api.token = payload["access_token"]
    status, payload = api.call("POST", "/identity/auth/switch-space",
                               {"space_id": args.space}, timeout=30)
    if status != 200:
        raise SystemExit(f"切换空间失败（{status}）：{payload}")
    api.token = payload["access_token"]
    status, me = api.call("GET", "/identity/auth/me", timeout=30)
    if status != 200:
        raise SystemExit(f"读取当前账号失败（{status}）：{me}")
    role = ((me or {}).get("user") or {}).get("platform_role")
    if role != "admin":
        raise SystemExit(
            f"当前账号 platform_role={role!r}，public 题库导入要求平台管理员（admin）。"
        )
    print(f"已登录 {args.email}（平台角色 {role}），空间 {args.space}，阶段 {args.stage}")

    files = []
    for base, _dirs, names in os.walk(args.root):
        for name in names:
            if name.endswith(".json") and name not in SKIP:
                files.append(os.path.join(base, name))
    files.sort()
    if args.limit:
        files = files[: args.limit]
    print(f"待导入文件：{len(files)} 个")

    totals = {"created": 0, "duplicate": 0, "failed": 0, "files_failed": 0}
    failed_files = []
    start = time.time()
    for index, path in enumerate(files, start=1):
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
            items = payload.get("items") if isinstance(payload, dict) else payload
        except Exception as exc:  # noqa: BLE001
            print(f"[{index}/{len(files)}] 读取失败 {path}: {exc}")
            totals["files_failed"] += 1
            failed_files.append(path)
            continue
        if not items:
            continue
        for item in items:
            item.setdefault("scope", "public")
            item.setdefault("stage_tag", args.stage)
        rel = os.path.relpath(path, args.root)
        if args.dry_run:
            print(f"[dry-run] {rel}: {len(items)} 题")
            continue
        status, result = api.call("POST", "/questions/import", {"items": items})
        if status != 200:
            print(f"[{index}/{len(files)}] 失败 {rel}（{status}）：{str(result)[:200]}")
            totals["files_failed"] += 1
            failed_files.append(path)
            continue
        totals["created"] += result.get("created", 0)
        totals["duplicate"] += result.get("duplicate", 0)
        totals["failed"] += result.get("failed", 0)
        print(f"[{index}/{len(files)}] {rel}: +{result.get('created', 0)} "
              f"dup={result.get('duplicate', 0)} fail={result.get('failed', 0)}")
        bad_items = [x for x in (result.get("items") or []) if x.get("status") == "failed"]
        for entry in bad_items[:3]:
            print(f"    item[{entry.get('index')}] 失败：{str(entry.get('error'))[:200]}")

    elapsed = round(time.time() - start, 1)
    print(f"完成：created={totals['created']} duplicate={totals['duplicate']} "
          f"failed={totals['failed']} files_failed={totals['files_failed']} 用时={elapsed}s")
    if totals["failed"] or totals["files_failed"] or failed_files:
        if failed_files:
            print("失败文件：")
            for path in failed_files:
                print(" ", path)
        print("存在失败，退出码 1。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
