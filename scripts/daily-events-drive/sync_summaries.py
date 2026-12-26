#!/usr/bin/env python3
"""从 Google Drive「Infofetcher 每日总结」拉取 Gemini 总结，长期备份 Markdown，并幂等发信抄送。

仅使用 Python 3 标准库。默认从环境变量读取配置：
- REMOTE (默认 ifx-drive:)
- SUMMARY_FOLDER (默认 Infofetcher 每日总结)
- RCLONE_CONFIG (默认 /root/.config/rclone/rclone.conf)
- SUMMARY_OUT_DIR (默认 /var/lib/infofetcher-daily-summaries)
- SUMMARY_EMAIL_MIN_DATE (默认 2026-12-26)
- SUMMARY_SMTP_HOST / SUMMARY_SMTP_PORT (默认 587) / SUMMARY_SMTP_USER / SUMMARY_SMTP_PASSWORD
- SUMMARY_MAIL_FROM (默认 Infofetcher <noreply@error.moe>)
- SUMMARY_MAIL_TO (默认 errorsliveforever@gmail.com)
- SUMMARY_MAIL_CC (默认 twobirdsfly2026@outlook.com)
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import smtplib
import ssl
import subprocess
import sys
import tempfile
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from urllib.parse import parse_qs, unquote, urlparse

PENDING_MARKER = "PENDING_GEMINI_SUMMARY"
MIN_CONTENT_CHARS = 200
FILENAME_RE = re.compile(r"^infofetcher-summary-(\d{4}-\d{2}-\d{2})\.(md|html|txt)$")
SKIP_EMAIL_STATUSES = ("sending", "sent", "backfilled_no_email", "sent_gmail_only_outlook_550")


def unwrap_google_url(url: str) -> str:
    """解包 Google 导出的 /url?q=... 或 /search?q=https://... 跳转链接。"""
    if not url:
        return url
    parsed = urlparse(url)
    if parsed.netloc in ("www.google.com", "google.com") and parsed.path in ("/url", "/search"):
        qs = parse_qs(parsed.query)
        target = qs.get("q") or qs.get("url")
        if target and target[0]:
            candidate = unquote(target[0])
            if candidate.startswith(("http://", "https://")):
                return candidate
    return url


class _GoogleDocHTMLToMarkdown(HTMLParser):
    """把 Google Docs 导出的 HTML 转为保留标题、列表、加粗与超链接的 Markdown。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip_depth = 0
        self._link_stack: list[str | None] = []
        self._in_li = False
        self._bold_depth = 0
        self._heading_level = 0
        self._bold_classes: set[str] = set()
        self._in_style = False
        self._style_buf: list[str] = []

    def _parse_style_bold_classes(self, css: str) -> None:
        for m in re.finditer(r"\.([a-zA-Z0-9_-]+)\s*\{([^}]*)\}", css):
            cls, body = m.group(1), m.group(2)
            if re.search(r"font-weight\s*:\s*(bold|[6-9]00)", body, re.I):
                self._bold_classes.add(cls)

    def _is_bold_span(self, attrs_dict: dict[str, str]) -> bool:
        style = attrs_dict.get("style", "")
        if re.search(r"font-weight\s*:\s*(bold|[6-9]00)", style, re.I):
            return True
        classes = attrs_dict.get("class", "").split()
        return any(c in self._bold_classes for c in classes)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}
        if t == "style":
            self._in_style = True
            self._style_buf = []
            return
        if t in ("script", "head", "title"):
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if t in ("h1", "h2", "h3", "h4"):
            self._heading_level = int(t[1])
            self.out.append("\n" + "#" * self._heading_level + " ")
        elif t == "p":
            if self.out and not self.out[-1].endswith("\n"):
                self.out.append("\n")
            if not self._in_li:
                self.out.append("\n")
        elif t == "li":
            self._in_li = True
            self.out.append("\n- ")
        elif t == "br":
            self.out.append("\n")
        elif t == "a":
            href = unwrap_google_url(ad.get("href", "").strip())
            if href and href.startswith(("http://", "https://", "mailto:")):
                self._link_stack.append(href)
                self.out.append("[")
            else:
                self._link_stack.append(None)
        elif t in ("b", "strong") or (t == "span" and self._is_bold_span(ad)):
            self._bold_depth += 1
            self.out.append("**")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "style":
            self._in_style = False
            self._parse_style_bold_classes("".join(self._style_buf))
            self._style_buf = []
            return
        if t in ("script", "head", "title"):
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if t in ("b", "strong") or (t == "span" and self._bold_depth > 0):
            if self._bold_depth > 0:
                self._bold_depth -= 1
                self.out.append("**")
        elif t == "a":
            if self._link_stack:
                href = self._link_stack.pop()
                if href:
                    self.out.append(f"]({href})")
        elif t in ("h1", "h2", "h3", "h4"):
            self._heading_level = 0
            self.out.append("\n")
        elif t == "p":
            self.out.append("\n")
        elif t == "li":
            self._in_li = False
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self._style_buf.append(data)
            return
        if self._skip_depth:
            return
        self.out.append(data.replace("\xa0", " "))

    def get_markdown(self) -> str:
        text = "".join(self.out)
        # 清理空加粗和连续多余空行
        text = re.sub(r"\*\*\s*\*\*", "", text)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        # 修复 Google Docs 导出中偶发把链接标签拆成 []()
        text = re.sub(r"\[\s*\]\(([^)]+)\)", r"\1", text)
        return text.strip() + "\n"


def html_to_markdown(raw_html: str) -> str:
    parser = _GoogleDocHTMLToMarkdown()
    parser.feed(raw_html)
    parser.close()
    return parser.get_markdown()


def _inline_md_to_html(text: str) -> str:
    """把行内 Markdown（转义后）的链接和加粗转为安全 HTML。"""
    escaped = html.escape(text)
    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda m: f'<a href="{m.group(2)}" style="color:#1a56db;text-decoration:none;">{m.group(1)}</a>',
        escaped,
    )
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    return escaped


def markdown_to_email_html(md_text: str, day: str) -> str:
    """把备份用 Markdown 渲染为简洁易读的内联样式邮件 HTML。"""
    parts: list[str] = []
    in_ul = False

    def close_ul() -> None:
        nonlocal in_ul
        if in_ul:
            parts.append("</ul>")
            in_ul = False

    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if not line:
            close_ul()
            continue
        hm = re.match(r"^(#{1,4})\s+(.*)$", line)
        if hm:
            close_ul()
            lvl = len(hm.group(1))
            size = {1: "20px", 2: "16px", 3: "15px", 4: "14px"}[lvl]
            parts.append(
                f'<h{lvl} style="margin:18px 0 8px;font-size:{size};line-height:1.4;color:#111827;">'
                f"{_inline_md_to_html(hm.group(2))}</h{lvl}>"
            )
        elif re.match(r"^[-*]\s+", line):
            if not in_ul:
                parts.append('<ul style="margin:6px 0 12px;padding-left:20px;color:#1f2937;">')
                in_ul = True
            item = re.sub(r"^[-*]\s+", "", line)
            parts.append(f'<li style="margin:5px 0;line-height:1.6;">{_inline_md_to_html(item)}</li>')
        else:
            close_ul()
            parts.append(f'<p style="margin:8px 0;line-height:1.65;color:#1f2937;">{_inline_md_to_html(line)}</p>')
    close_ul()
    body = "\n".join(parts)
    return (
        '<!DOCTYPE html><html><body style="margin:0;padding:20px;background:#f8fafc;'
        'font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',\'PingFang SC\',\'Microsoft YaHei\',sans-serif;">'
        '<div style="max-width:720px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;'
        'border-radius:8px;padding:24px 28px;">'
        f'<div style="font-size:12px;color:#6b7280;margin-bottom:8px;">Infofetcher 每日总结 · {html.escape(day)}</div>'
        f"{body}"
        "</div></body></html>"
    )


def is_valid_summary(markdown_text: str) -> bool:
    """判断拉取的内容是否为有效总结（非占位符且去空白长度达标）。"""
    if not markdown_text or PENDING_MARKER in markdown_text:
        return False
    compact = re.sub(r"\s+", "", markdown_text)
    return len(compact) >= MIN_CONTENT_CHARS


def atomic_write_text(path: Path, content: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def load_state(state_path: Path) -> dict[str, dict]:
    if not state_path.exists():
        return {}
    return json.loads(state_path.read_text(encoding="utf-8"))


def save_state(state_path: Path, state: dict[str, dict]) -> None:
    atomic_write_text(state_path, json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def parse_summary_file(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() == ".html":
        return html_to_markdown(raw)
    return raw.strip() + "\n"


def select_candidates(download_dir: Path) -> dict[str, Path]:
    """按日期选出优先级最高的文件：md > html > txt。"""
    priority = {".md": 3, ".html": 2, ".txt": 1}
    chosen: dict[str, Path] = {}
    for entry in sorted(download_dir.iterdir()):
        if not entry.is_file():
            continue
        m = FILENAME_RE.match(entry.name)
        if not m:
            continue
        day = m.group(1)
        prev = chosen.get(day)
        if prev is None or priority[entry.suffix.lower()] > priority[prev.suffix.lower()]:
            chosen[day] = entry
    return chosen


def send_summary_email(
    *,
    day: str,
    md_text: str,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    mail_from: str,
    mail_to: str,
    mail_cc: str,
    smtp_factory=smtplib.SMTP,
) -> str:
    msg = EmailMessage()
    msg["From"] = mail_from
    msg["To"] = mail_to
    if mail_cc:
        msg["Cc"] = mail_cc
    msg["Subject"] = f"Infofetcher 每日总结 · {day}"
    msg["Date"] = formatdate(localtime=True)
    msg_id = make_msgid(domain="error.moe")
    msg["Message-ID"] = msg_id
    msg.set_content(md_text)
    msg.add_alternative(markdown_to_email_html(md_text, day), subtype="html")

    with smtp_factory(smtp_host, smtp_port, timeout=30) as smtp:
        smtp.ehlo()
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        if smtp_user:
            smtp.login(smtp_user, smtp_password)
        smtp.send_message(msg)
    return msg_id


def sync_from_dir(
    *,
    download_dir: Path,
    out_dir: Path,
    min_email_date: str,
    dry_run: bool,
    smtp_config: dict | None,
    smtp_factory=smtplib.SMTP,
) -> dict[str, int]:
    """处理已下载目录中的总结文件，完成长期备份与幂等发信。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    state_path = out_dir / "state.json"
    state = load_state(state_path)
    stats = {"backed_up": 0, "emailed": 0, "skipped_pending": 0, "skipped_state": 0}

    candidates = select_candidates(download_dir)
    for day, src_path in sorted(candidates.items()):
        md_text = parse_summary_file(src_path)
        if not is_valid_summary(md_text):
            stats["skipped_pending"] += 1
            continue

        sha = hashlib.sha256(md_text.encode("utf-8")).hexdigest()
        dest_md = out_dir / f"infofetcher-summary-{day}.md"
        if not dest_md.exists() or hashlib.sha256(dest_md.read_bytes()).hexdigest() != sha:
            atomic_write_text(dest_md, md_text)
            stats["backed_up"] += 1

        entry = state.get(day, {})
        status = entry.get("email_status", "")
        if status in SKIP_EMAIL_STATUSES:
            if status == "sending":
                print(f"WARN day={day} email_status=sending (left untouched to avoid duplicate)", file=sys.stderr)
            stats["skipped_state"] += 1
            continue

        if day < min_email_date:
            state[day] = {
                "email_status": "backfilled_no_email",
                "sha256": sha,
                "backed_up_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            }
            save_state(state_path, state)
            stats["skipped_state"] += 1
            continue

        if dry_run:
            print(f"DRY-RUN would email day={day} sha256={sha[:12]} bytes={len(md_text.encode('utf-8'))}")
            continue

        if not smtp_config or not smtp_config.get("host"):
            raise RuntimeError("缺少 SUMMARY_SMTP_HOST 配置，无法发信")

        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        state[day] = {"email_status": "sending", "started_at": now_iso, "sha256": sha}
        save_state(state_path, state)
        try:
            msg_id = send_summary_email(
                day=day,
                md_text=md_text,
                smtp_host=smtp_config["host"],
                smtp_port=smtp_config["port"],
                smtp_user=smtp_config["user"],
                smtp_password=smtp_config["password"],
                mail_from=smtp_config["mail_from"],
                mail_to=smtp_config["mail_to"],
                mail_cc=smtp_config["mail_cc"],
                smtp_factory=smtp_factory,
            )
        except Exception as exc:
            state[day] = {
                "email_status": "failed",
                "failed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "error": str(exc)[:300],
                "sha256": sha,
            }
            save_state(state_path, state)
            raise

        state[day] = {
            "email_status": "sent",
            "sent_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "message_id": msg_id,
            "sha256": sha,
            "to": smtp_config["mail_to"],
            "cc": smtp_config["mail_cc"],
        }
        save_state(state_path, state)
        stats["emailed"] += 1

    return stats


def resend_single_day(
    *,
    day: str,
    only_to: str | None,
    out_dir: Path,
    dry_run: bool,
    smtp_config: dict | None,
    smtp_factory=smtplib.SMTP,
) -> dict[str, int]:
    """从本地备份目录读取指定日期总结并单独补发（不影响其他已送达收件人）。"""
    md_path = out_dir / f"infofetcher-summary-{day}.md"
    if not md_path.exists():
        raise FileNotFoundError(f"找不到本地总结备份：{md_path}")
    md_text = md_path.read_text(encoding="utf-8")
    if not is_valid_summary(md_text):
        raise ValueError(f"总结内容无效或仍为占位符：{md_path}")

    sha = hashlib.sha256(md_text.encode("utf-8")).hexdigest()
    mail_to = only_to or (smtp_config or {}).get("mail_to", "")
    mail_cc = "" if only_to else (smtp_config or {}).get("mail_cc", "")

    if dry_run:
        print(f"DRY-RUN would resend day={day} to={mail_to} cc={mail_cc or '-'} sha256={sha[:12]}")
        return {"emailed": 0}

    if not smtp_config or not smtp_config.get("host"):
        raise RuntimeError("缺少 SUMMARY_SMTP_HOST 配置，无法发信")

    state_path = out_dir / "state.json"
    state = load_state(state_path)
    prev = dict(state.get(day, {}))
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    state[day] = {**prev, "email_status": "sending", "started_at": now_iso, "sha256": sha}
    save_state(state_path, state)
    try:
        msg_id = send_summary_email(
            day=day,
            md_text=md_text,
            smtp_host=smtp_config["host"],
            smtp_port=smtp_config["port"],
            smtp_user=smtp_config["user"],
            smtp_password=smtp_config["password"],
            mail_from=smtp_config["mail_from"],
            mail_to=mail_to,
            mail_cc=mail_cc,
            smtp_factory=smtp_factory,
        )
    except Exception as exc:
        state[day] = {
            **prev,
            "email_status": "failed",
            "failed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "error": str(exc)[:300],
            "sha256": sha,
        }
        save_state(state_path, state)
        raise

    state[day] = {
        **prev,
        "email_status": "sent",
        "sent_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "message_id": msg_id,
        "sha256": sha,
        "resent_to": mail_to,
    }
    if not only_to:
        state[day]["to"] = mail_to
        state[day]["cc"] = mail_cc
    save_state(state_path, state)
    return {"emailed": 1}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步 Google Drive 每日总结到 OVH 并抄送邮件")
    parser.add_argument("--dry-run", action="store_true", help="只备份不发信")
    parser.add_argument("--resend-day", help="从本地备份单独补发指定日期（YYYY-MM-DD）")
    parser.add_argument("--only-to", help="与 --resend-day 配合，仅发给该邮箱且不抄送")
    args = parser.parse_args(argv)

    remote = os.environ.get("REMOTE", "ifx-drive:")
    folder = os.environ.get("SUMMARY_FOLDER", "Infofetcher 每日总结")
    rclone_config = os.environ.get("RCLONE_CONFIG", "/root/.config/rclone/rclone.conf")
    out_dir = Path(os.environ.get("SUMMARY_OUT_DIR", "/var/lib/infofetcher-daily-summaries"))
    min_email_date = os.environ.get("SUMMARY_EMAIL_MIN_DATE", "2026-12-26")

    smtp_config = {
        "host": os.environ.get("SUMMARY_SMTP_HOST", ""),
        "port": int(os.environ.get("SUMMARY_SMTP_PORT", "587")),
        "user": os.environ.get("SUMMARY_SMTP_USER", ""),
        "password": os.environ.get("SUMMARY_SMTP_PASSWORD", ""),
        "mail_from": os.environ.get("SUMMARY_MAIL_FROM", "Infofetcher <noreply@error.moe>"),
        "mail_to": os.environ.get("SUMMARY_MAIL_TO", "errorsliveforever@gmail.com"),
        "mail_cc": os.environ.get("SUMMARY_MAIL_CC", "twobirdsfly2026@outlook.com"),
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    lock_path = out_dir / ".sync.lock"
    with lock_path.open("w") as lock_fh:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} summary_sync skipped=locked")
            return 0

        if args.resend_day:
            res = resend_single_day(
                day=args.resend_day,
                only_to=args.only_to,
                out_dir=out_dir,
                dry_run=args.dry_run,
                smtp_config=smtp_config,
            )
            print(
                f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} summary_resend "
                f"day={args.resend_day} only_to={args.only_to or '-'} emailed={res['emailed']}"
            )
            return 0

        tmp_dir = Path(tempfile.mkdtemp(prefix="ifx-summary-"))
        try:
            cmd = [
                "rclone",
                "--config",
                rclone_config,
                "copy",
                f"{remote}{folder}",
                str(tmp_dir),
                "--drive-export-formats",
                "html",
            ]
            subprocess.run(cmd, check=True)
            stats = sync_from_dir(
                download_dir=tmp_dir,
                out_dir=out_dir,
                min_email_date=min_email_date,
                dry_run=args.dry_run,
                smtp_config=smtp_config,
            )
            print(
                f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} summary_sync "
                f"backed_up={stats['backed_up']} emailed={stats['emailed']} "
                f"pending={stats['skipped_pending']} skipped={stats['skipped_state']}"
            )
            return 0
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
