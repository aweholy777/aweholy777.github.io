#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_qt_library_v2.py — 產生新版 QT 影音庫資料（data/qtvideos_v2.json）。"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

from v2_common import BOOK_RE, ENTRY_RE, TESTAMENTS, compact_key, load_uploaded_v2  # noqa: E402

INDEX = REPO / "content" / "daily-qt"
OUT = REPO / "data" / "qtvideos_v2.json"
CSV = HERE / "yt_uploaded_v2.csv"


def decode_passage(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def build(uploaded: dict[tuple[str, str], dict]) -> dict:
    testaments = []
    # 以舊約 39 卷在前、新約 27 卷在後（與舊版 qtvideos.json 保持一致呈現順序）
    for tid, tname in reversed(TESTAMENTS):
        idx = INDEX / tid / "_index.md"
        books = []
        cur = None
        for line in idx.read_text(encoding="utf-8").splitlines():
            bm = BOOK_RE.match(line)
            if bm:
                cur = {
                    "name": bm.group(1).strip(),
                    "total": 0,
                    "passages": 0,
                    "videos": [],
                    "_seen": set(),
                }
                books.append(cur)
                continue
            if line.lstrip().startswith("- ["):
                em = ENTRY_RE.match(line)
                if not em or cur is None:
                    continue
                passage = decode_passage(em.group(2))
                slug = em.group(3)
                cur["total"] += 1
                ckey = compact_key(passage)
                if ckey not in cur["_seen"]:
                    cur["_seen"].add(ckey)
                    cur["passages"] += 1
                    rec = uploaded.get((tid, ckey))
                    if rec:
                        cur["videos"].append({
                            "slug": rec.get("slug") or slug,
                            "passage": passage,
                            "date": rec.get("slug") or slug,
                            "yt": rec["video_id"],
                        })
        for b in books:
            b.pop("_seen", None)
        testaments.append({
            "id": tid,
            "name": tname,
            "book_count": len(books),
            "video_count": sum(len(b["videos"]) for b in books),
            "passage_count": sum(b["passages"] for b in books),
            "books": books,
        })
    return {"testaments": testaments}


def main() -> int:
    uploaded = load_uploaded_v2(CSV)
    data = build(uploaded)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    total = 0
    for t in data["testaments"]:
        total += t["video_count"]
        print(f"{t['name']}: {t['book_count']} 卷, {t['video_count']} 支影片 / {t['passage_count']} 段經文")
    print(f"合計 {total} 支新版影片 -> {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
