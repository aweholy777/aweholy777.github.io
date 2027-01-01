#!/usr/bin/env python3
"""每日早上推播當日 QT 進度與經文（或含默想禱告）至指定 LINE 用戶。"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

REPO = Path(__file__).resolve().parents[2]
DEFAULT_MD = REPO / "content" / "today-qt.md"
DEFAULT_CONFIG = Path("/root/.cmtc-line-secrets/config.json")
LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"
TODAY_QT_URL = "https://cmtc.tw/today-qt/"
TAIPEI_TZ = dt.timezone(dt.timedelta(hours=8))
MAX_BUBBLE_LEN = 4500
MAX_BUBBLES = 5
VALID_MODES = ("scripture", "full")

_SHORTCODE_RE = re.compile(r"\{\{[<%].*?[>%]\}\}", re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_BOLD_HEADING_RE = re.compile(r"^\*\*([^*\n]+)\*\*", re.MULTILINE)


@dataclass(frozen=True)
class TodayQT:
    date_str: str
    reference: str
    title: str
    scripture: str
    devotional: str


def taipei_today() -> str:
    return dt.datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d")


def _parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.startswith("---\n"):
        return {}, normalized
    end = normalized.find("\n---\n", 4)
    if end == -1:
        return {}, normalized
    header = normalized[4:end]
    body = normalized[end + 5 :]
    meta: dict[str, str] = {}
    for line in header.splitlines():
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not m:
            continue
        val = m.group(2).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        meta[m.group(1)] = val
    return meta, body


def _clean_text(raw: str) -> str:
    cleaned = _SHORTCODE_RE.sub("", raw)
    cleaned = _HTML_TAG_RE.sub("", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [line.rstrip() for line in cleaned.splitlines()]
    collapsed = "\n".join(lines)
    collapsed = re.sub(r"\n{3,}", "\n\n", collapsed)
    return collapsed.strip()


def _extract_scripture(body: str, reference: str) -> str:
    quote_lines: list[str] = []
    in_quote = False
    for line in body.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(">"):
            in_quote = True
            content = stripped[1:]
            if content.startswith(" "):
                content = content[1:]
            quote_lines.append(content.rstrip())
        elif in_quote:
            break

    text = _clean_text("\n".join(quote_lines))
    lines = text.splitlines()
    if lines and reference:
        first_norm = re.sub(r"\s+", "", lines[0])
        ref_norm = re.sub(r"\s+", "", html.unescape(reference))
        if first_norm == ref_norm:
            lines = lines[1:]
    return "\n".join(lines).strip()


def _extract_devotional(body: str) -> str:
    m = re.search(r"^\*\*(?:2\.|二[、.])\s*[^*\n]+\*\*", body, re.MULTILINE)
    if not m:
        return ""
    section = body[m.start() :]
    section = _BOLD_HEADING_RE.sub(lambda match: f"【{match.group(1).strip()}】\n", section)
    return _clean_text(section)


def parse_today_qt(md_text: str) -> TodayQT:
    """從 content/today-qt.md 解析日期、進度、經文全文與默想禱告段落。"""
    meta, body = _parse_front_matter(md_text)
    date_val = meta.get("date", "")
    date_match = re.match(r"(\d{4}-\d{2}-\d{2})", date_val)
    date_str = date_match.group(1) if date_match else ""
    reference = html.unescape(meta.get("reference", "")).strip()
    title = html.unescape(meta.get("title", "")).strip()
    if not reference and title:
        reference = re.sub(r"^當日QT\s+\d{4}-\d{2}-\d{2}\s+", "", title).strip()

    scripture = _extract_scripture(body, reference)
    devotional = _extract_devotional(body)
    return TodayQT(
        date_str=date_str,
        reference=reference,
        title=title,
        scripture=scripture,
        devotional=devotional,
    )


def format_qt_message(qt: TodayQT, mode: str) -> str:
    """依對象模式組裝 LINE 純文字內容。"""
    if mode not in VALID_MODES:
        raise ValueError(f"不支援的發送模式：{mode!r}（僅支援 {VALID_MODES}）")
    if not qt.scripture:
        raise ValueError("無法從 today-qt.md 解析出經文全文。")

    header = f"📖 每日QT靈修｜{qt.date_str}\n進度：{qt.reference}"
    parts = [header, qt.scripture]
    if mode == "full":
        if not qt.devotional:
            raise ValueError("無法從 today-qt.md 解析出默想與禱告段落。")
        parts.append(qt.devotional)
    parts.append(f"🔗 {TODAY_QT_URL}")
    return "\n\n".join(parts)


def split_line_messages(
    text: str,
    max_len: int = MAX_BUBBLE_LEN,
    max_bubbles: int = MAX_BUBBLES,
) -> list[str]:
    """依段落或換行拆分成不超過 LINE 字數上限的訊息氣泡，不截斷漏字。"""
    text = text.strip()
    if not text:
        raise ValueError("訊息內容不可為空。")
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current:
            chunks.append(current)
            current = ""

    def append_piece(piece: str) -> None:
        nonlocal current
        while len(piece) > max_len:
            flush()
            chunks.append(piece[:max_len])
            piece = piece[max_len:]
        if not piece:
            return
        sep = "\n\n" if current else ""
        if len(current) + len(sep) + len(piece) <= max_len:
            current = f"{current}{sep}{piece}"
        else:
            flush()
            current = piece

    for para in text.split("\n\n"):
        if len(para) <= max_len:
            append_piece(para)
            continue
        flush()
        for line in para.split("\n"):
            if len(line) > max_len:
                flush()
                for i in range(0, len(line), max_len):
                    chunks.append(line[i : i + max_len])
                continue
            sep = "\n" if current else ""
            if len(current) + len(sep) + len(line) <= max_len:
                current = f"{current}{sep}{line}"
            else:
                flush()
                current = line
        flush()

    flush()
    if len(chunks) > max_bubbles:
        raise ValueError(f"訊息拆成 {len(chunks)} 則，超過 LINE 單次上限 {max_bubbles} 則。")
    return chunks


def _default_transport(url: str, headers: dict[str, str], payload: bytes) -> tuple[int, str]:
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


def push_line_messages(
    token: str,
    user_id: str,
    bubbles: list[str],
    transport: Callable[[str, dict[str, str], bytes], tuple[int, str]] = _default_transport,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """呼叫 LINE Push API 發送 1~5 則文字氣泡，遇到 429/5xx 最多重試 2 次。"""
    payload = json.dumps(
        {
            "to": user_id,
            "messages": [{"type": "text", "text": b} for b in bubbles],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    last_err = ""
    for attempt in range(3):
        try:
            status, body = transport(LINE_PUSH_URL, headers, payload)
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
            if attempt < 2:
                sleep_fn(3.0)
                continue
            raise RuntimeError(f"LINE Push 連線失敗：{last_err}") from exc

        if 200 <= status < 300:
            return
        last_err = f"HTTP {status}: {body[:200]}"
        if status in (429, 500, 502, 503, 504) and attempt < 2:
            sleep_fn(3.0)
            continue
        raise RuntimeError(f"LINE Push 失敗：{last_err}")

    raise RuntimeError(f"LINE Push 失敗：{last_err}")


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _save_state_atomic(path: Path, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def run_push(
    *,
    config_path: Path,
    state_path: Path,
    md_path: Path,
    target_date: str,
    dry_run: bool = False,
    only: str | None = None,
    force: bool = False,
    allow_stale: bool = False,
    transport: Callable[[str, dict[str, str], bytes], tuple[int, str]] = _default_transport,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> int:
    if not md_path.exists():
        print(f"X 找不到 QT 檔案：{md_path}", file=sys.stderr)
        return 1

    qt = parse_today_qt(md_path.read_text(encoding="utf-8-sig", errors="replace"))
    if not qt.date_str:
        print("X today-qt.md 缺少有效 date 欄位。", file=sys.stderr)
        return 1
    if qt.date_str != target_date and not allow_stale:
        print(
            f"X today-qt.md 日期為 {qt.date_str}，與今日 {target_date} 不符，已中止發送。",
            file=sys.stderr,
        )
        return 1

    cfg = _load_json(config_path, {})
    token = (cfg.get("channel_access_token") or "").strip()
    recipients = cfg.get("recipients") or []
    if not recipients:
        print("X 設定檔尚未設定任何 recipients。", file=sys.stderr)
        return 1
    if not dry_run and not token:
        print("X 設定檔缺少 channel_access_token。", file=sys.stderr)
        return 1

    selected = [
        r
        for r in recipients
        if only is None or only in (r.get("name"), r.get("user_id"))
    ]
    if not selected:
        print(f"X 找不到符合 --only={only} 的收件人。", file=sys.stderr)
        return 1

    state: dict[str, str] = _load_json(state_path, {})
    failures = 0

    for rec in selected:
        name = rec.get("name") or rec.get("user_id") or "未命名"
        uid = (rec.get("user_id") or "").strip()
        mode = (rec.get("mode") or "").strip()
        if not uid or mode not in VALID_MODES:
            print(f"X 收件人 {name} 設定無效（uid/mode）。", file=sys.stderr)
            failures += 1
            continue

        if not force and not dry_run and state.get(uid) == qt.date_str:
            print(f"SKIP {name}（{qt.date_str} 今日已發送過）")
            continue

        msg_text = format_qt_message(qt, mode)
        bubbles = split_line_messages(msg_text)

        if dry_run:
            lengths = [len(b) for b in bubbles]
            preview = bubbles[0][:140].replace("\n", " / ")
            print(f"DRY-RUN {name} ({mode}) | bubbles={len(bubbles)} lens={lengths} | {preview}...")
            continue

        try:
            push_line_messages(token, uid, bubbles, transport=transport, sleep_fn=sleep_fn)
            state[uid] = qt.date_str
            _save_state_atomic(state_path, state)
            print(f"OK {name} ({mode}) | date={qt.date_str} | bubbles={len(bubbles)}")
        except Exception as exc:  # noqa: BLE001
            print(f"X {name} 發送失敗：{exc}", file=sys.stderr)
            failures += 1

    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--state", type=Path, default=None)
    ap.add_argument("--md", type=Path, default=DEFAULT_MD)
    ap.add_argument("--date", default=taipei_today(), help="預期 QT 日期（YYYY-MM-DD）")
    ap.add_argument("--dry-run", action="store_true", help="只預覽組裝結果，不實際發送")
    ap.add_argument("--only", default=None, help="只對指定 name 或 user_id 發送")
    ap.add_argument("--force", action="store_true", help="忽略今日已發送紀錄強制重送")
    ap.add_argument("--allow-stale", action="store_true", help="允許發送非今日日期的文章")
    args = ap.parse_args(argv)

    state_path = args.state or (args.config.parent / "last_sent.json")
    return run_push(
        config_path=args.config,
        state_path=state_path,
        md_path=args.md,
        target_date=args.date,
        dry_run=args.dry_run,
        only=args.only,
        force=args.force,
        allow_stale=args.allow_stale,
    )


if __name__ == "__main__":
    sys.exit(main())
