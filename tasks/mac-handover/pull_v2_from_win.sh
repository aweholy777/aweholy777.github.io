#!/bin/bash
# pull_v2_from_win.sh — 從桌面「區網共用」或 SMB 掛載點把新版 QT 成片增量搬到 ~/qt_new_videos
# 為什麼不直接從 ~/Desktop 跑 launchd：macOS TCC 會阻擋 launchd 背景存取 Desktop。
set -uo pipefail

DEST="${HOME}/qt_new_videos"
OLD_DIR="${DEST}/old"
REPO="${HOME}/qtproject"
CSV="${REPO}/video-pipeline/yt_uploaded_v2.csv"

find_src() {
  for cand in "/Volumes/區網共用/qt_v2_queue" "${HOME}/mnt/LANShare/qt_v2_queue" "${HOME}/Desktop/區網共用/qt_v2_queue"; do
    if [ -d "${cand}" ]; then
      printf '%s\n' "${cand}"
      return 0
    fi
  done
  return 1
}

SRC="$(find_src || true)"
if [ -z "${SRC}" ] && [ -x "${HOME}/.qt_smb_mount.sh" ]; then
  bash "${HOME}/.qt_smb_mount.sh" || true
  SRC="$(find_src || true)"
fi

if [ -z "${SRC}" ]; then
  echo "✗ 找不到來源目錄（已檢查 ~/Desktop/區網共用/qt_v2_queue 與 ~/mnt/LANShare/qt_v2_queue）"
  exit 1
fi

mkdir -p "${DEST}" "${OLD_DIR}"
echo "== 來源：${SRC}"
echo "== 目標：${DEST}"

/usr/bin/python3 - "${SRC}" "${DEST}" "${OLD_DIR}" "${CSV}" <<'PYEOF'
import csv, os, shutil, sys
from pathlib import Path

src_root = Path(sys.argv[1])
dest_root = Path(sys.argv[2])
old_root = Path(sys.argv[3])
csv_path = Path(sys.argv[4])

uploaded_ids = set()
if csv_path.is_file():
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            aid = (row.get("article_id") or "").strip()
            if aid:
                uploaded_ids.add(aid)

copied = skipped = 0
for item_dir in sorted(src_root.iterdir()):
    if not item_dir.is_dir():
        continue
    aid = item_dir.name
    if aid in ("_work", "old"):
        continue
    if aid in uploaded_ids or (old_root / aid).exists():
        skipped += 1
        continue
    mp4 = item_dir / f"{aid}.mp4"
    if not mp4.is_file():
        continue
    dst_dir = dest_root / aid
    dst_dir.mkdir(parents=True, exist_ok=True)
    need_copy = False
    for name in (f"{aid}.mp4", f"{aid}_thumb.jpg", f"{aid}_youtube.json"):
        s = item_dir / name
        d = dst_dir / name
        if not s.is_file():
            continue
        if d.is_file() and d.stat().st_size == s.stat().st_size:
            continue
        tmp = d.with_name(d.name + ".tmp")
        shutil.copyfile(s, tmp)
        os.replace(tmp, d)
        need_copy = True
    if need_copy:
        copied += 1
    else:
        skipped += 1

print(f"同步完成：新增/更新 {copied} 支，略過既有/已上傳 {skipped} 支")
PYEOF
