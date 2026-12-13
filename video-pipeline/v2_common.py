#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2_common.py — 新版 QT 影片上傳、文章嵌入與影音庫建置的共用工具。"""
from __future__ import annotations

import csv
import html
import re
from pathlib import Path

ENTRY_RE = re.compile(r"^\s*-\s*\[(?:(.+?)\s*QT\s*)?(.+?)\]\((\d{4}-\d{2}-\d{2})/?\)")
BOOK_RE = re.compile(r"^\s*##\s+(.+?)\s*$")
TESTAMENTS = (("ntqt", "新約"), ("otqt", "舊約"))


def normalize_passage_key(title_or_ref: str) -> str:
    """正規化經文標題為一致鍵值（與 qt新影片/程式/parse_qt.py 相同規則）。"""
    s = html.unescape(title_or_ref or "")
    s = re.sub(r"^\s*\d{4}\s*[–—\-]\s*\d{1,2}\s*[–—\-]\s*\d{1,2}\s*", "", s).strip()
    s = re.sub(r"^QT\s*", "", s, flags=re.IGNORECASE).strip()
    s = s.replace("：", ":").replace("～", "~").replace("－", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s)


def compact_key(title_or_ref: str) -> str:
    """去空白的緊湊鍵值，避免書卷與章節間有無空白造成漏配。"""
    return re.sub(r"\s+", "", normalize_passage_key(title_or_ref))


def extract_title_from_md(md_path: Path) -> str:
    """讀取 Markdown front matter 的 title 欄位。"""
    try:
        with md_path.open(encoding="utf-8", errors="replace") as fh:
            for _ in range(10):
                line = next(fh)
                if line.startswith("title:"):
                    return line.split(":", 1)[1].strip().strip('"').strip("'")
    except (StopIteration, OSError):
        pass
    return ""


def build_bible_queue(repo: Path) -> list[dict]:
    """依 _index.md 聖經書卷與章節順序建立去重隊列（新約優先、舊約接續）。"""
    index_dir = repo / "content" / "daily-qt"
    items: list[dict] = []
    by_key: dict[tuple[str, str], dict] = {}
    order = 0

    for sub, tname in TESTAMENTS:
        idx = index_dir / sub / "_index.md"
        if not idx.exists():
            continue
        cur_book = ""
        for line in idx.read_text(encoding="utf-8", errors="replace").splitlines():
            bm = BOOK_RE.match(line)
            if bm:
                cur_book = bm.group(1).strip()
                continue
            em = ENTRY_RE.match(line)
            if not em:
                continue
            passage = re.sub(r"\s+", " ", html.unescape(em.group(2))).strip()
            slug = em.group(3)
            ckey = compact_key(passage)
            pkey = normalize_passage_key(passage)
            pair = (sub, ckey)
            if pair not in by_key:
                entry = {
                    "order": order,
                    "sub": sub,
                    "testament": tname,
                    "book": cur_book,
                    "passage_key": pkey,
                    "compact_key": ckey,
                    "passage": passage,
                    "slugs": [slug],
                    "latest_slug": slug,
                }
                by_key[pair] = entry
                items.append(entry)
                order += 1
            else:
                entry = by_key[pair]
                if slug not in entry["slugs"]:
                    entry["slugs"].append(slug)
                if slug > entry["latest_slug"]:
                    entry["latest_slug"] = slug
    return items


def build_article_passage_map(repo: Path) -> dict[tuple[str, str], list[Path]]:
    """掃描全部 QT 文章，依 (sub, compact_key) 分組（含同經文不同年份的所有文章）。"""
    index_dir = repo / "content" / "daily-qt"
    mapping: dict[tuple[str, str], list[Path]] = {}
    for sub, _ in TESTAMENTS:
        d = index_dir / sub
        if not d.exists():
            continue
        for md in sorted(d.glob("*.md")):
            if md.stem.startswith("_"):
                continue
            title = extract_title_from_md(md)
            if not title:
                continue
            ckey = compact_key(title)
            if not ckey:
                continue
            mapping.setdefault((sub, ckey), []).append(md)
    return mapping


def load_uploaded_v2(csv_path: Path) -> dict[tuple[str, str], dict]:
    """讀取 video-pipeline/yt_uploaded_v2.csv，以 (sub, compact_key) 為鍵回傳最新紀錄。"""
    uploaded: dict[tuple[str, str], dict] = {}
    if not csv_path.exists():
        return uploaded
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            sub = (row.get("sub") or "").strip()
            pkey = (row.get("passage_key") or "").strip()
            vid = (row.get("video_id") or "").strip()
            if not (sub and pkey and vid):
                continue
            uploaded[(sub, compact_key(pkey))] = {
                "passage_key": pkey,
                "article_id": (row.get("article_id") or "").strip(),
                "sub": sub,
                "slug": (row.get("slug") or "").strip(),
                "video_id": vid,
                "youtube_url": (row.get("youtube_url") or f"https://youtu.be/{vid}").strip(),
                "uploaded_at": (row.get("uploaded_at") or "").strip(),
            }
    return uploaded
