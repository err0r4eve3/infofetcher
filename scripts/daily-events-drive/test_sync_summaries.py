import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_summaries as ss


class _FakeSMTP:
    def __init__(self, host, port, timeout=30, sent_messages=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sent_messages = sent_messages if sent_messages is not None else []
        self.logged_in = None
        self.started_tls = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def ehlo(self):
        pass

    def starttls(self, context=None):
        self.started_tls = True

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, msg):
        self.sent_messages.append(msg)


class TestSyncSummaries(unittest.TestCase):
    def test_html_to_markdown_unwraps_google_links_and_keeps_structure(self):
        raw_html = (
            "<html><head><style>.c1{font-weight:700;}</style></head><body>"
            "<h1>Infofetcher 每日总结 2026-12-26</h1>"
            "<ul><li><span class='c1'>重要事件</span>：详情见 "
            '<a href="https://www.google.com/url?q=https%3A%2F%2Fexample.com%2Fnews%3Fa%3D1&amp;sa=D">原文报道</a>。'
            "</li></ul>"
            "<p>结论：待进一步核实。</p>"
            "</body></html>"
        )
        md = ss.html_to_markdown(raw_html)
        self.assertIn("# Infofetcher 每日总结 2026-12-26", md)
        self.assertIn("- **重要事件**：详情见 [原文报道](https://example.com/news?a=1)。", md)
        self.assertNotIn("google.com/url", md)

    def test_placeholder_and_short_content_rejected(self):
        self.assertFalse(ss.is_valid_summary("PENDING_GEMINI_SUMMARY 2026-12-26\n" + "字" * 300))
        self.assertFalse(ss.is_valid_summary("太短了"))
        self.assertTrue(ss.is_valid_summary("今日世界政治与前沿科技汇总。" * 20))

    def test_idempotent_email_sending_and_state_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            dl = Path(tmp) / "dl"
            out = Path(tmp) / "out"
            dl.mkdir()
            out.mkdir()

            body = "今日世界政治、地区局势、经济与前沿科技总结内容。" * 15
            (dl / "infofetcher-summary-2026-12-25.md").write_text(body, encoding="utf-8")
            (dl / "infofetcher-summary-2026-12-26.md").write_text(body, encoding="utf-8")
            (dl / "infofetcher-summary-2026-12-27.html").write_text(
                "<p>PENDING_GEMINI_SUMMARY 2026-12-27</p>", encoding="utf-8"
            )

            sent = []
            smtp_cfg = {
                "host": "mail.qtecrab.com",
                "port": 587,
                "user": "noreply@error.moe",
                "password": "secret",
                "mail_from": "Infofetcher <noreply@error.moe>",
                "mail_to": "errorsliveforever@gmail.com",
                "mail_cc": "twobirdsfly2026@outlook.com",
            }
            factory = lambda h, p, timeout=30: _FakeSMTP(h, p, timeout, sent)

            s1 = ss.sync_from_dir(
                download_dir=dl,
                out_dir=out,
                min_email_date="2026-12-26",
                dry_run=False,
                smtp_config=smtp_cfg,
                smtp_factory=factory,
            )
            self.assertEqual(s1["backed_up"], 2)
            self.assertEqual(s1["emailed"], 1)
            self.assertEqual(s1["skipped_pending"], 1)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["To"], "errorsliveforever@gmail.com")
            self.assertEqual(sent[0]["Cc"], "twobirdsfly2026@outlook.com")

            state = json.loads((out / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["2026-12-25"]["email_status"], "backfilled_no_email")
            self.assertEqual(state["2026-12-26"]["email_status"], "sent")
            self.assertFalse((out / "infofetcher-summary-2026-12-27.md").exists())

            # 第二次运行不再发信
            s2 = ss.sync_from_dir(
                download_dir=dl,
                out_dir=out,
                min_email_date="2026-12-26",
                dry_run=False,
                smtp_config=smtp_cfg,
                smtp_factory=factory,
            )
            self.assertEqual(s2["emailed"], 0)
            self.assertEqual(len(sent), 1)

            # 残留 sending 状态也不自动重发
            (dl / "infofetcher-summary-2026-12-28.md").write_text(body, encoding="utf-8")
            state["2026-12-28"] = {"email_status": "sending"}
            (out / "state.json").write_text(json.dumps(state), encoding="utf-8")
            s3 = ss.sync_from_dir(
                download_dir=dl,
                out_dir=out,
                min_email_date="2026-12-26",
                dry_run=False,
                smtp_config=smtp_cfg,
                smtp_factory=factory,
            )
            self.assertEqual(s3["emailed"], 0)
            self.assertEqual(len(sent), 1)

    def test_resend_single_day_only_to_and_file_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            dl = Path(tmp) / "dl"
            out = Path(tmp) / "out"
            dl.mkdir()
            out.mkdir()
            body = "今日世界政治、地区局势、经济与前沿科技总结内容。" * 15
            dest = out / "infofetcher-summary-2026-12-26.md"
            ss.atomic_write_text(dest, body)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o644)

            state_path = out / "state.json"
            ss.save_state(state_path, {"2026-12-26": {"email_status": "sent_gmail_only_outlook_550"}})
            (dl / "infofetcher-summary-2026-12-26.md").write_text(body, encoding="utf-8")

            sent = []
            smtp_cfg = {
                "host": "smtp.gmail.com",
                "port": 587,
                "user": "errorsliveforever@gmail.com",
                "password": "secret",
                "mail_from": "Infofetcher <errorsliveforever@gmail.com>",
                "mail_to": "errorsliveforever@gmail.com",
                "mail_cc": "twobirdsfly2026@outlook.com",
            }
            factory = lambda h, p, timeout=30: _FakeSMTP(h, p, timeout, sent)

            # 定时轮询跳过 sent_gmail_only_outlook_550
            s_skip = ss.sync_from_dir(
                download_dir=dl,
                out_dir=out,
                min_email_date="2026-12-26",
                dry_run=False,
                smtp_config=smtp_cfg,
                smtp_factory=factory,
            )
            self.assertEqual(s_skip["emailed"], 0)
            self.assertEqual(s_skip["skipped_state"], 1)

            # 单独补发只发给指定地址，不抄送
            res = ss.resend_single_day(
                day="2026-12-26",
                only_to="twobirdsfly2026@outlook.com",
                out_dir=out,
                dry_run=False,
                smtp_config=smtp_cfg,
                smtp_factory=factory,
            )
            self.assertEqual(res["emailed"], 1)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["To"], "twobirdsfly2026@outlook.com")
            self.assertIsNone(sent[0]["Cc"])
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["2026-12-26"]["email_status"], "sent")
            self.assertEqual(state["2026-12-26"]["resent_to"], "twobirdsfly2026@outlook.com")


if __name__ == "__main__":
    unittest.main()
