#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""yt_publish_v2.py — 依聖經書卷順序上傳新版 QT 影片至 YouTube（搭配縮圖與 _youtube.json）。

特點：
- 嚴格依 _index.md 聖經卷序（新約馬太→啟示錄，再接舊約）排序上傳。
- 紀錄寫入獨立的 video-pipeline/yt_uploaded_v2.csv，完全不干擾舊版 yt_uploaded.csv。
- 自動強制 privacyStatus（預設 public），並嘗試上傳 *_thumb.jpg 自訂縮圖。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

from v2_common import (  # noqa: E402
    build_bible_queue,
    compact_key,
    extract_title_from_md,
    load_uploaded_v2,
    normalize_passage_key,
)

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
CLIENT_SECRET = HERE / "client_secret.json"
TOKEN = HERE / "yt_token.json"
CSV_PATH = HERE / "yt_uploaded_v2.csv"
CSV_HEADERS = ["passage_key", "article_id", "sub", "slug", "video_id", "youtube_url", "uploaded_at"]
ID_RE = re.compile(r"^(nt|ot)_(\d{4}-\d{2}-\d{2})$")


def default_source_dir() -> Path:
    if sys.platform == "win32":
        return Path(r"C:\區網共用\qt_v2_queue")
    return Path.home() / "qt_new_videos"


def get_service(allow_interactive: bool = True):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as exc:
                raise RuntimeError(f"YouTube token 更新失敗：{exc}") from exc
        elif allow_interactive:
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
            creds = flow.run_local_server(port=0)
        else:
            raise RuntimeError("YouTube 憑證無效且為非互動模式（--auto），請先手動重新授權。")
        TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=creds)


def scan_candidates(source_dir: Path, repo: Path) -> list[dict]:
    """掃描待傳新版影片，依聖經書卷序排序。"""
    if not source_dir.exists():
        return []

    queue = build_bible_queue(repo)
    order_map = {(item["sub"], item["compact_key"]): item for item in queue}
    candidates: list[dict] = []

    for mp4 in sorted(source_dir.rglob("*.mp4")):
        rel_parts = mp4.relative_to(source_dir).parts
        if any(p in ("old", "_work") for p in rel_parts):
            continue
        m = ID_RE.match(mp4.stem)
        if not m:
            continue
        test_prefix, slug = m.groups()
        sub = "ntqt" if test_prefix == "nt" else "otqt"
        aid = mp4.stem
        folder = mp4.parent
        meta_path = folder / f"{aid}_youtube.json"
        thumb_path = folder / f"{aid}_thumb.jpg"

        meta = {}
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))

        md_path = repo / "content" / "daily-qt" / sub / f"{slug}.md"
        raw_title = extract_title_from_md(md_path) if md_path.is_file() else (meta.get("verse_ref") or "")
        pkey = normalize_passage_key(raw_title)
        ckey = compact_key(raw_title)
        qitem = order_map.get((sub, ckey))

        candidates.append({
            "article_id": aid,
            "sub": sub,
            "slug": slug,
            "passage_key": qitem["passage_key"] if qitem else pkey,
            "compact_key": ckey,
            "book": qitem["book"] if qitem else "",
            "order": qitem["order"] if qitem else len(queue) + 100000,
            "mp4_path": mp4,
            "thumb_path": thumb_path if thumb_path.is_file() else None,
            "meta": meta,
        })

    candidates.sort(key=lambda c: (c["order"], c["slug"], c["article_id"]))
    return candidates


def upload_video(yt, item: dict, privacy: str) -> str:
    from googleapiclient.http import MediaFileUpload

    meta = item["meta"]
    title = (meta.get("title") or f"【每日QT靈修】{item['passage_key']}")[:100]
    desc = (meta.get("description") or f"城市宣培中心 每日QT靈修\nhttps://cmtc.tw/daily-qt/{item['sub']}/{item['slug']}/")[:4900]
    tags = meta.get("tags") or ["每日QT", "靈修", "讀經", "城市宣培中心"]
    category_id = str(meta.get("category_id") or "27")

    body = {
        "snippet": {
            "title": title,
            "description": desc,
            "tags": tags[:30],
            "categoryId": category_id,
            "defaultLanguage": "zh-TW",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(
        str(item["mp4_path"]),
        chunksize=8 * 1024 * 1024,
        resumable=True,
        mimetype="video/mp4",
    )
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"  上傳進度 {int(status.progress() * 100)}%", flush=True)
    vid = resp["id"]

    if item["thumb_path"] is not None:
        try:
            thumb_media = MediaFileUpload(str(item["thumb_path"]), mimetype="image/jpeg")
            yt.thumbnails().set(videoId=vid, media_body=thumb_media).execute()
            print(f"  縮圖已上傳：{item['thumb_path'].name}", flush=True)
        except Exception as exc:
            print(f"  ⚠️ 縮圖上傳失敗（影片本身已成功）：{exc}", flush=True)
    return vid


def append_csv(csv_path: Path, item: dict, vid: str) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if is_new:
            w.writerow(CSV_HEADERS)
        w.writerow([
            item["passage_key"],
            item["article_id"],
            item["sub"],
            item["slug"],
            vid,
            f"https://youtu.be/{vid}",
            datetime.now().isoformat(timespec="seconds"),
        ])
        fh.flush()
        os.fsync(fh.fileno())


def is_quota_error(exc: Exception) -> bool:
    txt = str(exc).lower()
    return getattr(getattr(exc, "resp", None), "status", None) == 403 and ("quota" in txt or "limit" in txt or "upload" in txt)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source-dir", type=Path, default=default_source_dir())
    ap.add_argument("--csv", type=Path, default=CSV_PATH)
    ap.add_argument("--auto", action="store_true", help="自動掃描並依聖經卷序上傳待傳影片")
    ap.add_argument("--limit", type=int, default=1, help="auto 模式單次上限（預設 1）")
    ap.add_argument("--video-id", help="指定單一文章 ID（例 nt_2026-04-06）")
    ap.add_argument("--privacy", default="public", choices=["public", "unlisted", "private"])
    ap.add_argument("--dry-run", action="store_true", help="只列出排序隊列，不上傳、不寫檔")
    args = ap.parse_args(argv)

    uploaded = load_uploaded_v2(args.csv)
    all_items = scan_candidates(args.source_dir, REPO)

    if args.video_id:
        pending = [it for it in all_items if it["article_id"] == args.video_id]
        if not pending:
            print(f"找不到指定影片：{args.video_id}（來源目錄：{args.source_dir}）", file=sys.stderr)
            return 1
    else:
        pending = [it for it in all_items if (it["sub"], it["compact_key"]) not in uploaded]

    if args.dry_run:
        print(f"來源目錄：{args.source_dir}")
        print(f"掃描總數：{len(all_items)}｜已上傳(v2)：{len(uploaded)}｜待傳：{len(pending)}")
        for i, it in enumerate(pending[:15], 1):
            thumb_tag = "有縮圖" if it["thumb_path"] else "無縮圖"
            print(f"  {i:2d}. [order={it['order']:4d}] {it['article_id']} ({it['book']} / {it['passage_key']}) [{thumb_tag}]")
        return 0

    if not args.auto and not args.video_id:
        print("請指定 --auto 或 --video-id（或先用 --dry-run 檢視隊列）")
        return 1

    if not pending:
        print("目前沒有待上傳的新版影片。")
        return 0

    yt = get_service(allow_interactive=not args.auto)
    from googleapiclient.errors import HttpError

    done = 0
    for it in pending:
        if args.auto and done >= args.limit:
            break
        if (it["sub"], it["compact_key"]) in uploaded and not args.video_id:
            continue
        print(f"上傳 [{it['order']}] {it['article_id']}：{it['passage_key']}（privacy={args.privacy}）", flush=True)
        try:
            vid = upload_video(yt, it, args.privacy)
        except HttpError as exc:
            if is_quota_error(exc):
                print(f"QUOTA_LIMIT_HIT：{exc}", flush=True)
                return 2
            print(f"上傳失敗 {it['article_id']}（HTTP {getattr(exc.resp, 'status', '?')}）：{exc}", flush=True)
            continue
        append_csv(args.csv, it, vid)
        uploaded[(it["sub"], it["compact_key"])] = {"video_id": vid}
        print(f"OK {it['article_id']} → https://youtu.be/{vid}", flush=True)
        done += 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
