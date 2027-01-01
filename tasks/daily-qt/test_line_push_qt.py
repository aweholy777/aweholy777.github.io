#!/usr/bin/env python3
"""line_push_qt.py 的純標準庫單元測試。"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import line_push_qt as mod  # noqa: E402

SAMPLE_MD = """---
title: "當日QT 2027-01-02 路加福音 1：8~25"
date: 2027-01-02T06:00:00+08:00
draft: false
type: today-qt
reference: "路加福音 1：8~25"
archive_date: "2022-01-02"
---

![](/images/qt.jpg)

> 路加福音 1：8&#126;25  
> 1：8 撒迦利亞按班次供職。  
> 1：9 掣籤進殿燒香。  

<p class="today-qt-note">今日進度依《活潑的生命》每日讀經。</p>

**1. 經文誦讀**

（經文如上）

**2. 今天默想經文**
路 1：13 不要害怕，因為你的祈禱已經被聽見了。

**3. 分享默想經文**
神在看似沉默的時候仍在預備。&#126;

**4. 今天的回應**
在等候中繼續忠心。

**5. 回應禱告**
主啊，求祢堅固我的信心，阿們！
"""


class LinePushQTTest(unittest.TestCase):
    def test_parse_and_format_modes(self) -> None:
        qt = mod.parse_today_qt(SAMPLE_MD)
        self.assertEqual(qt.date_str, "2027-01-02")
        self.assertEqual(qt.reference, "路加福音 1：8~25")
        self.assertIn("1：8 撒迦利亞按班次供職。", qt.scripture)
        self.assertNotIn("路加福音 1：8~25", qt.scripture)

        msg_s = mod.format_qt_message(qt, "scripture")
        self.assertIn("2027-01-02", msg_s)
        self.assertIn("路加福音 1：8~25", msg_s)
        self.assertIn("1：9 掣籤進殿燒香。", msg_s)
        self.assertNotIn("今天默想經文", msg_s)

        msg_f = mod.format_qt_message(qt, "full")
        self.assertIn("【2. 今天默想經文】", msg_f)
        self.assertIn("【5. 回應禱告】", msg_f)
        self.assertIn("仍在預備。~", msg_f)
        self.assertNotIn("&#126;", msg_f)
        self.assertNotIn("1. 經文誦讀", msg_f)
        self.assertNotIn("today-qt-note", msg_f)

    def test_legacy_chinese_headings_supported(self) -> None:
        legacy_md = """---
title: "2016 – 12 – 16 QT 詩篇 34篇11~22節"
date: 2027-01-02T06:00:00+08:00
---

![](/images/qt.jpg)
> 34：11 敬畏耶和華的道。

**一、經文誦讀三遍**

**二、今天領受經文**34：13 禁止舌頭不出惡言。
"""
        qt = mod.parse_today_qt(legacy_md)
        msg_f = mod.format_qt_message(qt, "full")
        self.assertIn("【二、今天領受經文】\n34：13 禁止舌頭不出惡言。", msg_f)


    def test_split_long_message_preserves_content(self) -> None:
        paras = [f"段落{i}：" + ("讚美主" * 350) for i in range(10)]
        long_text = "\n\n".join(paras)
        self.assertGreater(len(long_text), 9500)

        bubbles = mod.split_line_messages(long_text, max_len=4500, max_bubbles=5)
        self.assertGreaterEqual(len(bubbles), 3)
        self.assertLessEqual(len(bubbles), 5)
        for b in bubbles:
            self.assertLessEqual(len(b), 4500)

        rejoined = "".join(b.replace("\n", "") for b in bubbles)
        expected = long_text.replace("\n", "")
        self.assertEqual(rejoined, expected)

    def test_stale_date_rejected_unless_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            md = root / "today-qt.md"
            cfg = root / "config.json"
            state = root / "last_sent.json"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            cfg.write_text(
                json.dumps(
                    {
                        "channel_access_token": "SECRET_TOK_123",
                        "recipients": [{"name": "A", "user_id": "U111", "mode": "scripture"}],
                    }
                ),
                encoding="utf-8",
            )

            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc = mod.run_push(
                    config_path=cfg,
                    state_path=state,
                    md_path=md,
                    target_date="2027-01-03",
                )
            self.assertEqual(rc, 1)
            self.assertIn("不符", err_buf.getvalue())

            called: list[str] = []

            def fake_transport(url: str, headers: dict[str, str], payload: bytes) -> tuple[int, str]:
                called.append(json.loads(payload.decode())["to"])
                return 200, "{}"

            rc_ok = mod.run_push(
                config_path=cfg,
                state_path=state,
                md_path=md,
                target_date="2027-01-03",
                allow_stale=True,
                transport=fake_transport,
            )
            self.assertEqual(rc_ok, 0)
            self.assertEqual(called, ["U111"])

    def test_dedup_partial_failure_and_token_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            md = root / "today-qt.md"
            cfg = root / "config.json"
            state = root / "last_sent.json"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            secret = "SUPER_SECRET_TOKEN_XYZ"
            cfg.write_text(
                json.dumps(
                    {
                        "channel_access_token": secret,
                        "recipients": [
                            {"name": "P1", "user_id": "U001", "mode": "scripture"},
                            {"name": "P2", "user_id": "U002", "mode": "full"},
                        ],
                    }
                ),
                encoding="utf-8",
            )

            sent_payloads: list[dict] = []

            def flaky_transport(url: str, headers: dict[str, str], payload: bytes) -> tuple[int, str]:
                self.assertEqual(headers["Authorization"], f"Bearer {secret}")
                body = json.loads(payload.decode("utf-8"))
                sent_payloads.append(body)
                if body["to"] == "U002":
                    return 400, '{"message":"bad user"}'
                return 200, "{}"

            out_buf, err_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc1 = mod.run_push(
                    config_path=cfg,
                    state_path=state,
                    md_path=md,
                    target_date="2027-01-02",
                    transport=flaky_transport,
                    sleep_fn=lambda _: None,
                )
            self.assertEqual(rc1, 1)
            self.assertNotIn(secret, out_buf.getvalue() + err_buf.getvalue())
            saved = json.loads(state.read_text(encoding="utf-8"))
            self.assertEqual(saved, {"U001": "2027-01-02"})

            # Second run should skip U001 and retry only U002
            sent_payloads.clear()

            def ok_transport(url: str, headers: dict[str, str], payload: bytes) -> tuple[int, str]:
                sent_payloads.append(json.loads(payload.decode("utf-8")))
                return 200, "{}"

            rc2 = mod.run_push(
                config_path=cfg,
                state_path=state,
                md_path=md,
                target_date="2027-01-02",
                transport=ok_transport,
                sleep_fn=lambda _: None,
            )
            self.assertEqual(rc2, 0)
            self.assertEqual([p["to"] for p in sent_payloads], ["U002"])
            self.assertIn("【5. 回應禱告】", sent_payloads[0]["messages"][0]["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
