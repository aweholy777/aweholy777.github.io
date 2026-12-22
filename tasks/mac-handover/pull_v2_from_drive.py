#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pull_v2_from_drive.py — 從 Google Drive 補齊尚未上傳主頻道的 v2 成片（Mac mini 用）。

流程：
1. 依 content/daily-qt/_index.md 的聖經書卷順序建立 v2 隊列（新約先、舊約接續）。
2. 跳過 video-pipeline/yt_uploaded_v2.csv 已上傳的經文（(sub, compact_key) 比對）。
3. 只看隊列最前面的 --buffer 筆：本機 ~/qt_new_videos/<id>/ 三檔已齊全就跳過，
   其餘最多抓 --batch 筆。
4. 到 Drive 的「QT影音備份/新版_v2/<id>/」下載 <id>.mp4、<id>_thumb.jpg、
   <id>_youtube.json 到 _work 暫存，逐檔核對 size 與 md5Checksum，
   三檔都通過才整併成 ~/qt_new_videos/<id>/。

憑證一律放家目錄，不進 git repo：
    ~/.cmtc-drive-secrets/token.json
    ~/.cmtc-drive-secrets/client_secret.json（僅重新授權時參考）
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from googleapiclient.http import MediaIoBaseDownload

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PIPELINE_DIR = REPO / "video-pipeline"
sys.path.insert(0, str(PIPELINE_DIR))

from v2_common import build_article_passage_map, build_bible_queue, load_uploaded_v2  # noqa: E402

DEFAULT_DEST = Path.home() / "qt_new_videos"
SECRETS_DIR = Path.home() / ".cmtc-drive-secrets"
DEFAULT_TOKEN = SECRETS_DIR / "token.json"
DEFAULT_CLIENT_SECRET = SECRETS_DIR / "client_secret.json"

DRIVE_ROOT_NAME = "QT影音備份"
V2_ROOT_NAME = "新版_v2"
WORK_DIR_NAME = "_work"
FOLDER_MIME = "application/vnd.google-apps.folder"
DRIVE_FILE_FIELDS = "id,name,mimeType,md5Checksum,size"
DOWNLOAD_CHUNK = 16 * 1024 * 1024
MD5_CHUNK_SIZE = 4 * 1024 * 1024


# ---------------------------------------------------------------- 基本工具


def setup_console() -> None:
    """Windows 主控台可能是 cp950，統一改成 UTF-8 並避免因特殊字元中斷。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def md5_file(path: str | Path) -> str:
    """分塊串流計算 MD5，不把整支影片讀進記憶體。"""
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(MD5_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def required_names(item_id: str) -> tuple[str, str, str]:
    return (
        f"{item_id}.mp4",
        f"{item_id}_thumb.jpg",
        f"{item_id}_youtube.json",
    )


def local_complete(dest: Path, item_id: str) -> bool:
    """~/qt_new_videos/<id>/ 三檔是否都已齊全且非空。"""
    folder = dest / item_id
    for name in required_names(item_id):
        path = folder / name
        try:
            if not path.is_file() or path.stat().st_size <= 0:
                return False
        except OSError:
            return False
    return True


# ---------------------------------------------------------------- 隊列


def candidate_ids(entry: dict[str, Any]) -> list[str]:
    """同一個經文可能有多個年份的 slug，依 latest_slug 優先、其餘新到舊排列。"""
    sub = entry.get("sub") or ""
    prefix = "nt" if sub.lower().startswith("nt") else "ot"
    slugs: list[str] = []
    for slug in [entry.get("latest_slug") or ""] + list(reversed(entry.get("slugs") or [])):
        slug = (slug or "").strip()
        if slug and slug not in slugs:
            slugs.append(slug)
    return [f"{prefix}_{slug}" for slug in slugs]


def build_plan(
    queue: list[dict[str, Any]],
    uploaded: dict[tuple[str, str], dict[str, Any]],
    dest: Path,
    buffer_size: int,
    batch_size: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """回傳（buffer 窗口、待下載清單、本機已齊全筆數）。"""
    window: list[dict[str, Any]] = []
    for entry in queue:
        if (entry.get("sub"), entry.get("compact_key")) in uploaded:
            continue
        window.append(entry)
        if len(window) >= buffer_size:
            break

    plan: list[dict[str, Any]] = []
    local_ready = 0
    for entry in window:
        if any(local_complete(dest, item_id) for item_id in candidate_ids(entry)):
            local_ready += 1
            continue
        plan.append(entry)
        if len(plan) >= batch_size:
            break
    return window, plan, local_ready


# ---------------------------------------------------------------- Google 授權


def load_drive_credentials(token_path: str | Path, client_secret_path: str | Path) -> Any:
    """載入 Drive 授權；過期自動 refresh 並回寫 token.json。"""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    token_path = Path(token_path).expanduser()
    if not token_path.exists():
        raise FileNotFoundError(
            f"找不到授權檔 {token_path}；請把 Windows 端 資料/secrets/token.json "
            f"複製到該位置（用戶端憑證放 {Path(client_secret_path).expanduser()}）"
        )

    creds = Credentials.from_authorized_user_file(str(token_path))
    if creds.valid:
        return creds
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.write_text(creds.to_json(), encoding="utf-8")
        try:
            os.chmod(token_path, 0o600)
        except OSError:
            pass
        return creds
    raise RuntimeError("Google Drive 授權已失效且無法自動更新，請重新複製 token.json")


def build_drive_service(creds: Any) -> Any:
    from googleapiclient.discovery import build

    return build("drive", "v3", credentials=creds, cache_discovery=False)


# ---------------------------------------------------------------- Drive 讀取


def _escape_query(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def list_children(drive: Any, parent_id: str) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    page_token: str | None = None
    query = f"'{_escape_query(parent_id)}' in parents and trashed = false"
    while True:
        response = (
            drive.files()
            .list(
                q=query,
                fields=f"nextPageToken, files({DRIVE_FILE_FIELDS})",
                pageSize=1000,
                pageToken=page_token,
                spaces="drive",
            )
            .execute()
        )
        files.extend(response.get("files") or [])
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return files


def folder_index(drive: Any, parent_id: str) -> dict[str, dict[str, Any]]:
    """資料夾名稱 → metadata；同名的話取第一筆（Drive 不允許同層同名資料夾）。"""
    return {
        meta["name"]: meta
        for meta in list_children(drive, parent_id)
        if meta.get("mimeType") == FOLDER_MIME
    }


def find_folder_id(drive: Any, parent_id: str, name: str) -> str | None:
    for meta in list_children(drive, parent_id):
        if meta.get("mimeType") == FOLDER_MIME and meta.get("name") == name:
            return meta["id"]
    return None


def resolve_item_folder(
    entry: dict[str, Any],
    folders: dict[str, dict[str, Any]],
    logger=print,
) -> tuple[str, str] | None:
    """依 latest_slug → 其他 slug 找 Drive 上對應的 <sub>_<slug> 資料夾。"""
    for item_id in candidate_ids(entry):
        meta = folders.get(item_id)
        if meta:
            return item_id, meta["id"]
    logger(
        f"[warn] Drive 找不到 {candidate_ids(entry)[0]}"
        f"（{entry.get('passage') or ''}），跳過。"
    )
    return None


# ---------------------------------------------------------------- 下載


def download_file(drive: Any, file_id: str, dest: str | Path) -> None:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = drive.files().get_media(fileId=file_id)
    with open(dest, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=DOWNLOAD_CHUNK)
        done = False
        while not done:
            _, done = downloader.next_chunk()


def verify_download(path: str | Path, meta: dict[str, Any]) -> bool:
    """實際檔案大小與 MD5 必須等於 Drive metadata。"""
    path = Path(path)
    expected_size = meta.get("size")
    expected_md5 = (meta.get("md5Checksum") or "").lower()
    if expected_size is None or not expected_md5:
        return False
    try:
        if path.stat().st_size != int(expected_size):
            return False
    except (OSError, TypeError, ValueError):
        return False
    return md5_file(path) == expected_md5


def download_item(
    drive: Any,
    folder_id: str,
    item_id: str,
    dest: Path,
    logger=print,
) -> bool:
    """三檔先下載到 _work 並逐一核對，全部通過才整併成 dest/<id>/。"""
    files = {meta["name"]: meta for meta in list_children(drive, folder_id)}
    work_dir = dest / WORK_DIR_NAME / item_id
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    try:
        for name in required_names(item_id):
            meta = files.get(name)
            if not meta:
                logger(f"[warn] Drive 缺少 {item_id}/{name}，跳過。")
                return False
            target = work_dir / name
            download_file(drive, meta["id"], target)
            if not verify_download(target, meta):
                logger(f"[warn] {item_id}/{name} 下載後大小或 MD5 與 Drive 不符，跳過。")
                return False

        final_dir = dest / item_id
        shutil.rmtree(final_dir, ignore_errors=True)
        try:
            os.replace(work_dir, final_dir)
        except OSError:
            shutil.move(str(work_dir), str(final_dir))
        return True
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)


# ---------------------------------------------------------------- 主流程


def main(argv: list[str] | None = None) -> int:
    setup_console()
    parser = argparse.ArgumentParser(
        description="從 Google Drive（QT影音備份/新版_v2）補齊尚未上傳主頻道的 v2 成片"
    )
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--buffer", type=int, default=24, help="往前看幾筆隊列（預設 24）")
    parser.add_argument("--batch", type=int, default=5, help="單次最多下載幾筆（預設 5）")
    parser.add_argument("--drive-root-name", default=DRIVE_ROOT_NAME)
    parser.add_argument("--token", type=Path, default=DEFAULT_TOKEN)
    parser.add_argument("--client-secret", type=Path, default=DEFAULT_CLIENT_SECRET)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    dest = Path(args.dest).expanduser()
    buffer_size = max(int(args.buffer), 1)
    batch_size = max(int(args.batch), 1)

    queue = build_bible_queue(REPO)
    if not queue:
        print(f"[warn] 讀不到聖經隊列：{REPO / 'content' / 'daily-qt'}")
        return 1

    # _index.md 只列單一年份 slug，需補入同經文所有年份文章（例：2017 與 2022），否則 Drive 若用舊年份命名會漏抓
    article_map = build_article_passage_map(REPO)
    for entry in queue:
        for md in article_map.get((entry.get("sub"), entry.get("compact_key"))) or []:
            if md.stem not in entry["slugs"]:
                entry["slugs"].append(md.stem)
        if entry["slugs"]:
            entry["latest_slug"] = max(entry["slugs"])

    uploaded = load_uploaded_v2(PIPELINE_DIR / "yt_uploaded_v2.csv")
    window, plan, local_ready = build_plan(
        queue, uploaded, dest, buffer_size, batch_size
    )

    print(
        f"隊列前 {len(window)} 筆：本機已齊全 {local_ready} 筆、待下載 {len(plan)} 筆"
        f"（buffer={buffer_size}, batch={batch_size}）"
    )
    for entry in plan:
        print(f"  - {candidate_ids(entry)[0]}  {entry.get('passage') or ''}")

    if args.dry_run:
        print("[dry-run] 不下載、不改動任何檔案。")
        return 0
    if not plan:
        print("沒有需要下載的成片。")
        return 0

    dest.mkdir(parents=True, exist_ok=True)
    try:
        creds = load_drive_credentials(args.token, args.client_secret)
    except Exception as exc:
        print(f"[warn] Google Drive 授權不可用，本次跳過：{exc}")
        return 1

    try:
        drive = build_drive_service(creds)
        root_id = find_folder_id(drive, "root", args.drive_root_name)
        if root_id is None:
            print(f"[warn] Drive 找不到資料夾「{args.drive_root_name}」，本次跳過。")
            return 1
        v2_root_id = find_folder_id(drive, root_id, V2_ROOT_NAME)
        if v2_root_id is None:
            print(
                f"[warn] Drive 找不到資料夾「{args.drive_root_name}/{V2_ROOT_NAME}」，"
                "本次跳過。"
            )
            return 1
        folders = folder_index(drive, v2_root_id)
    except Exception as exc:
        print(f"[warn] Drive API 失敗，本次跳過：{exc}")
        return 1

    ok = failed = 0
    for entry in plan:
        resolved = resolve_item_folder(entry, folders)
        if resolved is None:
            failed += 1
            continue
        item_id, folder_id = resolved
        try:
            if download_item(drive, folder_id, item_id, dest):
                ok += 1
                print(f"[ok] {item_id} 已下載並通過 MD5/大小核對")
            else:
                failed += 1
        except Exception as exc:
            failed += 1
            print(f"[warn] 下載失敗 {item_id}：{exc}")

    work_root = dest / WORK_DIR_NAME
    try:
        if work_root.is_dir() and not any(work_root.iterdir()):
            work_root.rmdir()
    except OSError:
        pass

    print(f"摘要：下載 {ok} 筆、失敗/略過 {failed} 筆；目標資料夾 {dest}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
