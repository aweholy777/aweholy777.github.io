#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""embed_v2_videos.py — 依 yt_uploaded_v2.csv 將新版 YouTube 播放器嵌入對應 QT 文章。

規則：
- 位置：每日 QT 文章「經文引文塊（> ...）」下方、「1.經文3遍 / 1. 經文誦讀」標題上方。
- 涵蓋：同一段經文的不同年份文章全部同步嵌入該支新版影片。
- 冪等：若已在目標位置且 video_id 相同則跳過；若位置不對或為舊 video_id 則自動替換至正確位置。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

from v2_common import build_article_passage_map, load_uploaded_v2  # noqa: E402

CSV_PATH = HERE / "yt_uploaded_v2.csv"
YT_LINE_RE = re.compile(r"^\s*\{\{<\s*youtube\s+([A-Za-z0-9_-]+)\s*>\}\}\s*$")
SEC1_RE = re.compile(r"^\s*(?:\*\*|#{1,4}\s*)?1\s*[\.、]")


def _detect_eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _strip_existing_youtube(lines: list[str]) -> tuple[list[str], bool]:
    """移除文章既有的 {{< youtube ... >}} 行並清掉多餘連續空行。"""
    out: list[str] = []
    removed = False
    for line in lines:
        if YT_LINE_RE.match(line):
            removed = True
            # 若前一行與下一行都是空行，略過多餘空行在後面統一整理
            continue
        out.append(line)
    if not removed:
        return lines, False
    # 壓縮超過兩行的連續空白行
    cleaned: list[str] = []
    blank_run = 0
    for line in out:
        if line.strip() == "":
            blank_run += 1
            if blank_run <= 1:
                cleaned.append(line)
        else:
            blank_run = 0
            cleaned.append(line)
    return cleaned, True


def _find_insert_index(lines: list[str]) -> int:
    """找出應插入 {{< youtube ... >}} 的行索引（在 1. 標題上方、經文引文下方）。"""
    # 1) 跳過 front matter
    start = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                start = i + 1
                break

    # 2) 優先定位「1.經文3遍 / 1. 經文誦讀 / 1.完成讀三遍」這一行
    for i in range(start, len(lines)):
        if SEC1_RE.match(lines[i]):
            return i

    # 3) 若無「1.」標題（極少數 2016 早期文），放在前段連續 > 引文塊之後
    in_quote = False
    last_quote = None
    for i in range(start, len(lines)):
        if lines[i].lstrip().startswith(">"):
            in_quote = True
            last_quote = i
        elif in_quote and lines[i].strip() != "":
            break
    if last_quote is not None:
        return last_quote + 1

    return len(lines)


def embed_into_text(text: str, video_id: str) -> tuple[str, bool]:
    """回傳 (新內容, 是否有變動)。"""
    eol = _detect_eol(text)
    raw_lines = text.splitlines()
    target_line = f"{{{{< youtube {video_id} >}}}}"

    stripped, _ = _strip_existing_youtube(raw_lines)
    idx = _find_insert_index(stripped)

    before = stripped[:idx]
    after = stripped[idx:]
    while before and before[-1].strip() == "":
        before.pop()
    while after and after[0].strip() == "":
        after.pop(0)

    new_lines = before + ["", target_line, ""] + after
    trailing_eol = eol if text.endswith(("\n", "\r")) or not text else ""
    new_text = eol.join(new_lines) + trailing_eol

    # 檢查是否與原本語意相同（只差既有位置空行數或完全相同）
    if new_text == text:
        return text, False
    return new_text, True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", type=Path, default=CSV_PATH)
    ap.add_argument("--apply", action="store_true", help="實際寫入檔案（預設為 dry-run）")
    ap.add_argument("--dry-run", action="store_true", help="只印出將更新的文章數與範例")
    args = ap.parse_args(argv)

    uploaded = load_uploaded_v2(args.csv)
    if not uploaded:
        print("yt_uploaded_v2.csv 目前無紀錄，無須更新文章。")
        return 0

    article_map = build_article_passage_map(REPO)
    matched_files = 0
    changed_files = 0
    missing_passages = 0

    for pair, info in sorted(uploaded.items()):
        mds = article_map.get(pair)
        if not mds:
            missing_passages += 1
            continue
        vid = info["video_id"]
        for md in mds:
            matched_files += 1
            orig = md.read_text(encoding="utf-8")
            updated, dirty = embed_into_text(orig, vid)
            if dirty:
                changed_files += 1
                if args.apply:
                    md.write_text(updated, encoding="utf-8", newline="")
                else:
                    print(f"[would-embed] {md.relative_to(REPO)} <- {vid}")

    mode = "已寫入" if args.apply else "dry-run（未寫檔）"
    print(f"{mode}：對應文章 {matched_files} 篇、更新 {changed_files} 篇、找不到對應經文 {missing_passages} 筆。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
