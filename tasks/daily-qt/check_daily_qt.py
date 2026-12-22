#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日 07:30 檢查線上 https://cmtc.tw/today-qt/ 是否已顯示今天日期。

- 正常（頁面含今天日期）：記錄 OK 並靜默退出（exit 0）。
- 異常（未更新）且帶 --auto-heal：直接呼叫 daily_qt_local.py（.venv 直跑＋失敗叫 OMP）補救。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GH_FULL = r"C:\Program Files\GitHub CLI\gh.exe"
LOCAL_UPDATER = REPO / "tasks" / "daily-qt" / "daily_qt_local.py"
LOG_FILE = REPO / "tasks" / "daily-qt" / "daily-qt-task.log"
WORKFLOW = "daily-qt.yml"
LIVE = "https://cmtc.tw/today-qt/"
UA = "Mozilla/5.0 (cmtc-daily-qt-check)"
TAIPEI_TZ = dt.timezone(dt.timedelta(hours=8))


def taipei_today() -> str:
    return dt.datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d")


def resolve_python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.is_file():
            return str(cand)
    return str(exe)


def log(msg: str) -> None:
    ts = dt.datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M:%S")
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] [check] {msg}\n")
    except OSError:
        pass


def sh(args: list[str], timeout: int = 120):
    try:
        return subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(REPO),
            timeout=timeout,
        )
    except Exception:
        return None


def fetch_page() -> str:
    req = urllib.request.Request(
        LIVE + f"?cb={dt.datetime.now().timestamp()}",
        headers={"User-Agent": UA},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--auto-heal", action="store_true", help="線上頁面未更新時自動呼叫 daily_qt_local.py 補產")
    args = ap.parse_args(argv)

    today = taipei_today()
    try:
        html = fetch_page()
    except Exception as exc:
        msg = f"⚠️ 抓不到 {LIVE}（{exc}）"
        log(msg)
        print(msg)
        return 1

    if today in html:
        log(f"OK 線上 {LIVE} 已更新為 {today}")
        return 0

    dates = re.findall(r"20\d{2}-\d{2}-\d{2}", html)
    shown = max(dates) if dates else "（找不到日期）"
    msg = f"❌ 今日QT頁面沒有更新（今天 {today}，頁面停在 {shown}）"
    log(msg)
    print(msg)

    if args.auto_heal and LOCAL_UPDATER.is_file():
        log("觸發 auto-heal：呼叫 daily_qt_local.py（含 OMP 備援）")
        r = sh([resolve_python(), str(LOCAL_UPDATER)], timeout=420)
        if r and r.returncode == 0:
            log("auto-heal 完成（rc=0）")
            return 0
        log(f"auto-heal 失敗（rc={r.returncode if r else -1}）")
        return 1

    gh = GH_FULL if os.path.exists(GH_FULL) else shutil.which("gh")
    r = sh([gh, "run", "list", "--workflow", WORKFLOW, "--limit", "1", "--json", "conclusion,createdAt,url,databaseId"]) if gh else None
    if r and r.returncode == 0:
        try:
            runs = json.loads(r.stdout or "[]")
            if runs:
                run = runs[0]
                print(f"排程最新一次：{(run.get('createdAt') or '')[:10]} → {run.get('conclusion')} {run.get('url') or ''}")
        except Exception:
            pass
    return 1


if __name__ == "__main__":
    sys.exit(main())
