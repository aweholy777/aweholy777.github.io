#!/usr/bin/env python3
"""每天台北 00:05 在本機用專案 .venv 產生「當日QT」並推上 GitHub；失敗時自動呼叫 OMP 補救。

流程：
  1. git pull --rebase --autostash origin main
  2. 執行 generate_today_qt.py 產生 content/today-qt.md
  3. 有變更時 commit → gh auth switch --user aweholy777 → git push origin main
  4. 若上述任一步失敗且未停用 --no-omp-fallback，改呼叫本機 omp（magpie/group/free-all）
     嘗試診斷、補產、hugo 驗證並 push（務必以 stdin=DEVNULL 避免卡在 readPipedInput）。

執行紀錄寫入 tasks/daily-qt/daily-qt-task.log（已被 .gitignore 忽略）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GH = r"C:\Program Files\GitHub CLI\gh.exe"
GEN = REPO / "tasks" / "daily-qt" / "generate_today_qt.py"
LOG_FILE = REPO / "tasks" / "daily-qt" / "daily-qt-task.log"
OMP_DEFAULT = Path.home() / ".local" / "bin" / "omp.exe"
TAIPEI_TZ = dt.timezone(dt.timedelta(hours=8))


def taipei_today() -> str:
    return dt.datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d")


def resolve_python() -> str:
    """確保若以 pythonw.exe 啟動，子程序仍改用 python.exe 以完整擷取輸出。"""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.is_file():
            return str(cand)
    return str(exe)


def resolve_omp() -> str | None:
    found = shutil.which("omp")
    if found:
        return found
    if OMP_DEFAULT.is_file():
        return str(OMP_DEFAULT)
    return None


def log(msg: str) -> None:
    ts = dt.datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def sh(args: list[str], timeout: int = 300) -> tuple[int, str, str]:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    try:
        r = subprocess.run(
            args,
            cwd=str(REPO),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        return r.returncode, r.stdout or "", r.stderr or ""
    except subprocess.TimeoutExpired:
        return -1, "", "TIMEOUT: " + " ".join(args)
    except Exception as exc:  # noqa: BLE001
        return -1, "", f"EXEC_ERROR: {exc}"


def run_omp_fallback(today: str, reason: str) -> int:
    omp_bin = resolve_omp()
    if not omp_bin:
        err = f"X 當日QT 失敗且找不到 omp 執行檔：{reason}"
        log(err)
        print(err, file=sys.stderr)
        return 1

    prompt = (
        f"D:\\AI成品\\qtproject 的每日當日QT自動更新在 {today} 失敗。\n"
        f"失敗原因摘要：\n{reason}\n\n"
        "請照以下步驟處理：\n"
        "1. 先讀 AGENTS.md 的每日QT規範（第 4、5、8 節）。\n"
        "2. 執行 git pull --rebase --autostash origin main。\n"
        f"3. 用 .venv\\Scripts\\python.exe tasks\\daily-qt\\generate_today_qt.py 檢查並產生 {today} 的 content\\today-qt.md"
        "（若來源解析失敗，可查 duranno.tw / CGN YouTube RSS / cmtc.tw/api/daily-reference 並補救或用 --reference 指定）。\n"
        "4. 執行 .\\hugo.exe --minify --buildFuture 確認 0 錯誤。\n"
        "5. 執行 gh auth switch --user aweholy777，只 git add content/today-qt.md，"
        f'commit 訊息為 "daily-qt: {today} 當日QT 自動補救（OMP）"，再 git push origin main。\n'
        "完成後簡潔回報結果。"
    )
    log(f"啟動 OMP 免費模型補救：{reason[:200]}")
    rc, out, err = sh(
        [
            omp_bin,
            "--no-session",
            "--model",
            "magpie/group/free-all",
            "--auto-approve",
            "--cwd",
            str(REPO),
            "-p",
            prompt,
        ],
        timeout=360,
    )
    tail = (out or err or "").strip()[-600:]
    if rc == 0:
        log(f"OMP 補救執行結束（rc=0）：{tail}")
        return 0
    msg = f"X 當日QT 失敗且 OMP 補救也失敗（rc={rc}）：{tail}"
    log(msg)
    print(msg, file=sys.stderr)
    return 1


def run_pipeline() -> tuple[bool, str]:
    today = taipei_today()
    py = resolve_python()

    rc, out, err = sh(["git", "pull", "--rebase", "--autostash", "origin", "main"], 240)
    if rc != 0:
        return False, f"git pull 失敗：{(err or out)[-400:]}"

    rc, out, err = sh([py, str(GEN)], 300)
    if rc != 0:
        return False, f"generate_today_qt.py 失敗（{today}）：{(err or out)[-400:]}"

    rc, out, _ = sh(["git", "status", "--porcelain", "content/today-qt.md"], 60)
    if not out.strip():
        log(f"OK {today} 當日QT 無變更（已最新）")
        return True, "no-change"

    sh(["git", "add", "content/today-qt.md"], 60)
    rc, out, err = sh(["git", "commit", "-m", f"daily-qt: {today} 當日QT 自動更新（本機 .venv）"], 120)
    if rc != 0:
        return False, f"git commit 失敗（{today}）：{(err or out)[-400:]}"

    if os.path.exists(GH):
        sh([GH, "auth", "switch", "--user", "aweholy777"], 60)

    rc, out, err = sh(["git", "push", "origin", "main"], 240)
    if rc != 0:
        sh(["git", "pull", "--rebase", "--autostash", "origin", "main"], 240)
        rc, out, err = sh(["git", "push", "origin", "main"], 240)
    if rc != 0:
        return False, f"git push 失敗（{today}）：{(err or out)[-400:]}"

    log(f"OK {today} 當日QT 已自動產生並推送")
    return True, "pushed"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-omp-fallback", action="store_true", help="失敗時不呼叫 OMP 補救")
    args = ap.parse_args(argv)

    today = taipei_today()
    ok, detail = run_pipeline()
    if ok:
        return 0

    log(f"WARN {today} 本機管線失敗：{detail}")
    if args.no_omp_fallback:
        print(f"X {detail}", file=sys.stderr)
        return 1
    return run_omp_fallback(today, detail)


if __name__ == "__main__":
    sys.exit(main())
