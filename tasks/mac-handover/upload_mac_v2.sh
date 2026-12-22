#!/bin/bash
# upload_mac_v2.sh — 新版 QT 影片 Mac mini 排序滴傳（每小時 :05 執行 1 支）
#
# 流程：
#   1. 先從 Google Drive（QT影音備份/新版_v2）補齊尚未上傳主頻道的成片
#   2. git pull --rebase --autostash
#   3. yt_publish_v2.py --auto --limit 1（嚴格依聖經書卷順序、public、含縮圖、寫入 yt_uploaded_v2.csv）
#   4. embed_v2_videos.py --apply（在對應 QT 文章的經文下方、「1. ...」標題上方嵌入播放器）
#   5. build_qt_library_v2.py（更新 data/qtvideos_v2.json 新版影音庫）
#   6. 只 stage 變更的 csv / qtvideos_v2.json / content/daily-qt → commit → push
#   7. 已上傳的影片資料夾搬入 ~/qt_new_videos/old/
#
# 用法：
#   bash tasks/mac-handover/upload_mac_v2.sh --check
#   bash tasks/mac-handover/upload_mac_v2.sh

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
PY="${REPO}/.venv/bin/python"
PY3="/usr/bin/python3"
[ -x "${PY3}" ] || PY3="$(command -v python3 || echo /usr/bin/python3)"

SRC_DIR="${HOME}/qt_new_videos"
OLD_DIR="${SRC_DIR}/old"
CSV="${REPO}/video-pipeline/yt_uploaded_v2.csv"
LOG="${HOME}/upload_mac_v2.log"
PAUSE_FLAG="${HOME}/upload_v2_pause.flag"
LOCK="${HOME}/.qt-upload-mac-v2.lock"
DAILY_CAP=24

CHECK_ONLY=0
[ "${1:-}" = "--check" ] && CHECK_ONLY=1

log() { printf '%s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "${LOG}"; }

last24=0
if [ -f "${CSV}" ]; then
  last24="$("${PY3}" - "${CSV}" <<'PYEOF'
import csv, sys
from datetime import datetime, timedelta
cut = datetime.now() - timedelta(hours=24)
n = 0
with open(sys.argv[1], encoding="utf-8-sig") as f:
    for row in csv.DictReader(f):
        try:
            t = datetime.fromisoformat((row.get("uploaded_at") or "").strip())
            if t >= cut:
                n += 1
        except Exception:
            pass
print(n)
PYEOF
  )"
fi

if [ "${CHECK_ONLY}" = "1" ]; then
  log "=== v2 檢查模式（不上傳）==="
  log "repo        : ${REPO}"
  log "python      : $("${PY}" -V 2>&1 || echo '缺 .venv → 先跑 install_mac.sh')"
  log "影片目錄    : ${SRC_DIR}"
  log "待傳隊列    : $("${PY}" "${REPO}/video-pipeline/yt_publish_v2.py" --dry-run --source-dir "${SRC_DIR}" 2>&1 | head -6)"
  log "csv 已上傳  : $(( $(wc -l < "${CSV}" 2>/dev/null || echo 1) - 1 )) 支"
  log "過去24小時  : ${last24} 支（上限 ${DAILY_CAP}）"
  log "憑證        : client_secret=$([ -f "${REPO}/video-pipeline/client_secret.json" ] && echo 有 || echo 缺) / yt_token=$([ -f "${REPO}/video-pipeline/yt_token.json" ] && echo 有 || echo 缺)"
  log "Drive 憑證  : token=$([ -f "${HOME}/.cmtc-drive-secrets/token.json" ] && echo 有 || echo 缺) / client_secret=$([ -f "${HOME}/.cmtc-drive-secrets/client_secret.json" ] && echo 有 || echo 缺)"
  exit 0
fi

acquire_lock() {
  if mkdir "${LOCK}" 2>/dev/null; then
    printf '%s\n' "$$" > "${LOCK}/pid"
    return 0
  fi
  lock_pid="$(cat "${LOCK}/pid" 2>/dev/null || true)"
  if [ -n "${lock_pid}" ] && kill -0 "${lock_pid}" 2>/dev/null; then
    log "上一趟還在跑（pid=${lock_pid}），本次跳過。"
    return 1
  fi
  rm -f "${LOCK}/pid"
  if rmdir "${LOCK}" 2>/dev/null && mkdir "${LOCK}" 2>/dev/null; then
    printf '%s\n' "$$" > "${LOCK}/pid"
    return 0
  fi
  return 1
}

release_lock() {
  [ "$(cat "${LOCK}/pid" 2>/dev/null || true)" = "$$" ] || return 0
  rm -f "${LOCK}/pid"
  rmdir "${LOCK}" 2>/dev/null || true
}

acquire_lock || exit 0
trap release_lock EXIT

cd "${REPO}" || { log "找不到 repo：${REPO}"; exit 1; }

# 1. 從 Google Drive「QT影音備份/新版_v2」補齊尚未上傳主頻道的成片（憑證放 ~/.cmtc-drive-secrets，不進 git repo）
#    斷網或 Drive API 失敗只會印警告，`|| true` 確保不中斷後面本機既有緩衝的上傳。
#    仍需改走區網共用 SMB 拉檔時，執行時設 ENABLE_SMB_PULL=1。
if [ "${ENABLE_SMB_PULL:-0}" = "1" ]; then
  if [ -d "/Volumes/區網共用/qt_v2_queue" ] || [ -d "${HOME}/mnt/LANShare/qt_v2_queue" ] || [ -d "${HOME}/Desktop/區網共用/qt_v2_queue" ] || [ -x "${HOME}/.qt_smb_mount.sh" ]; then
    bash "${HERE}/pull_v2_from_win.sh" >>"${LOG}" 2>&1 || true
  fi
else
  "${PY}" "${HERE}/pull_v2_from_drive.py" --dest "${SRC_DIR}" --buffer "${PULL_BUFFER:-24}" --batch "${PULL_BATCH:-5}" >>"${LOG}" 2>&1 || true
fi

# 2. 檢查暫停旗標
if [ -f "${PAUSE_FLAG}" ]; then
  until_epoch="$(tr -dc '0-9' < "${PAUSE_FLAG}")"
  if [ -n "${until_epoch}" ] && [ "${until_epoch}" -gt "$(date +%s)" ]; then
    until_fmt="$(date -r "${until_epoch}" '+%Y-%m-%d %H:%M' 2>/dev/null || date -d "@${until_epoch}" '+%Y-%m-%d %H:%M' 2>/dev/null || echo "${until_epoch}")"
    log "暫停中（到 ${until_fmt}），本次跳過。"
    exit 0
  fi
  rm -f "${PAUSE_FLAG}"
fi

if [ "${last24}" -ge "${DAILY_CAP}" ]; then
  log "過去 24 小時已傳 ${last24} 支，已達上限 ${DAILY_CAP}，跳過。"
  exit 0
fi

# 3. 同步 repo
git pull --rebase --autostash 2>&1 | tee -a "${LOG}" | tail -2

# 4. 上傳 1 支新版影片（嚴格依聖經書卷順序）
log "=== v2 滴傳開始 ==="
"${PY}" video-pipeline/yt_publish_v2.py --auto --limit 1 --privacy public --source-dir "${SRC_DIR}" 2>&1 | tee -a "${LOG}"
up_exit="${PIPESTATUS[0]}"

if [ "${up_exit}" = "2" ]; then
  echo $(( $(date +%s) + 86400 )) > "${PAUSE_FLAG}"
  log "碰到 YouTube 配額上限（exit=2），已暫停 24 小時。"
  exit 0
fi

# 5. 自動嵌入對應 QT 文章並重建新版影音庫資料
"${PY}" video-pipeline/embed_v2_videos.py --apply 2>&1 | tee -a "${LOG}"
"${PY}" video-pipeline/build_qt_library_v2.py 2>&1 | tee -a "${LOG}"

# 6. 只提交本次新版相關異動
git add video-pipeline/yt_uploaded_v2.csv data/qtvideos_v2.json 2>/dev/null || true
git diff --name-only HEAD -- content/daily-qt | while IFS= read -r f; do
  [ -n "${f}" ] && git add -- "${f}"
done

PUSH_OK=0
if [ -n "$(git status --porcelain -- video-pipeline/yt_uploaded_v2.csv data/qtvideos_v2.json content/daily-qt)" ]; then
  git commit -m "v2 upload: $(date '+%Y-%m-%d %H:%M')" >>"${LOG}" 2>&1
  if git pull --rebase --autostash >>"${LOG}" 2>&1 && git push >>"${LOG}" 2>&1; then
    PUSH_OK=1
    log "已 push 至 main（Cloudflare Pages 將自動更新網站）"
  else
    log "⚠️ git push 失敗，留待下一班重試"
  fi
else
  log "本次無新上傳或文章無變動。"
  unpushed="$(git rev-list --count origin/main..HEAD 2>/dev/null || echo 1)"
  if [ "${unpushed}" = "0" ]; then
    PUSH_OK=1
  fi
fi

# 7. 把已上傳（存在於 yt_uploaded_v2.csv）的資料夾搬入 old/；確認已 push 成功後只保留最近 KEEP_OLD 筆
KEEP_OLD="${KEEP_OLD:-48}"
mkdir -p "${OLD_DIR}"
"${PY3}" - "${CSV}" "${SRC_DIR}" "${OLD_DIR}" "${PUSH_OK}" "${KEEP_OLD}" <<'PYEOF' 2>&1 | tee -a "${LOG}"
import csv, shutil, sys
from pathlib import Path

csv_path, src_dir, old_dir = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
push_ok = sys.argv[4] == "1"
keep_old = max(int(sys.argv[5]), 0)
if not csv_path.is_file():
    sys.exit(0)
done_order = {}
with csv_path.open(encoding="utf-8-sig", newline="") as fh:
    for idx, row in enumerate(csv.DictReader(fh)):
        aid = (row.get("article_id") or "").strip()
        if aid:
            done_order[aid] = ((row.get("uploaded_at") or "").strip(), idx)

moved = 0
for aid in sorted(done_order):
    p = src_dir / aid
    if p.is_dir():
        dst = old_dir / aid
        if dst.exists():
            shutil.rmtree(dst)
        shutil.move(str(p), str(dst))
        moved += 1

pruned = 0
if push_ok:
    old_dirs = [d for d in old_dir.iterdir() if d.is_dir()]
    old_dirs.sort(
        key=lambda d: done_order.get(d.name, ("", -1)),
        reverse=True,
    )
    for d in old_dirs[keep_old:]:
        shutil.rmtree(d)
        pruned += 1

print(f"已歸檔 {moved} 個資料夾到 old/，保留最新 {keep_old} 個、清理舊檔 {pruned} 個（push_ok={push_ok}）")
PYEOF

log "=== v2 完成 ==="
