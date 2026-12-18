"""Persist and optionally publish the generated Markdown digest."""

import html
import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml

LOGGER = logging.getLogger(__name__)


def _inline_markdown_to_html(text: str) -> str:
    pattern = re.compile(r"\[([^\]]+)\]\(([^)]+)\)|\*\*(.+?)\*\*")
    chunks: list[str] = []
    position = 0
    for match in pattern.finditer(text):
        chunks.append(html.escape(text[position : match.start()]))
        if match.group(1) is not None:
            label, url = match.group(1), match.group(2).strip()
            if urlsplit(url).scheme.lower() in {"http", "https"}:
                chunks.append(
                    f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
                )
            else:
                chunks.append(html.escape(label))
        else:
            chunks.append(f"<strong>{html.escape(match.group(3))}</strong>")
        position = match.end()
    chunks.append(html.escape(text[position:]))
    return "".join(chunks)


def _markdown_to_html(markdown: str) -> str:
    output = ['<!doctype html><html><body style="font-family:Arial,sans-serif;line-height:1.5">']
    in_list = False

    def close_list() -> None:
        if in_list:
            output.append("</ul>")

    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped:
            close_list()
            in_list = False
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        bullet = re.match(r"^[-*]\s+(.+)$", stripped)
        if heading:
            close_list()
            in_list = False
            level = len(heading.group(1))
            output.append(f"<h{level}>{_inline_markdown_to_html(heading.group(2))}</h{level}>")
        elif bullet:
            if not in_list:
                output.append("<ul>")
                in_list = True
            output.append(f"<li>{_inline_markdown_to_html(bullet.group(1))}</li>")
        else:
            close_list()
            in_list = False
            output.append(f"<p>{_inline_markdown_to_html(stripped)}</p>")
    close_list()
    output.append("</body></html>")
    return "\n".join(output)


def send_email_digest(
    date_str: str,
    markdown: str,
    to_email: str | None = None,
    sample: bool = False,
) -> bool:
    """Email a digest via Brevo's HTTPS API when configured, otherwise SMTP."""
    brevo_api_key = os.getenv("BREVO_API_KEY")
    recipient = to_email or os.getenv("EMAIL_TO")
    if brevo_api_key:
        sender = os.getenv("BREVO_SENDER_EMAIL")
        missing = [
            name
            for name, value in (
                ("BREVO_SENDER_EMAIL", sender),
                ("EMAIL_TO or to_email", recipient),
            )
            if not value
        ]
        if missing:
            LOGGER.info("Email delivery skipped: missing %s", ", ".join(missing))
            return False
        subject = f"{'[SAMPLE] ' if sample else ''}AI Security Daily Digest — {date_str}"
        try:
            response = httpx.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": brevo_api_key, "accept": "application/json"},
                json={
                    "sender": {"name": "AI Security Research Agent", "email": sender},
                    "to": [{"email": recipient}],
                    "subject": subject,
                    "textContent": markdown,
                    "htmlContent": _markdown_to_html(markdown),
                },
                timeout=20,
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            LOGGER.error("Brevo email delivery failed: %s", error)
            return False
        LOGGER.info("Digest email sent to %s via Brevo", recipient)
        return True

    host = os.getenv("SMTP_HOST") or "smtp.gmail.com"
    try:
        port = int(os.getenv("SMTP_PORT") or "465")
    except ValueError:
        LOGGER.error("Email delivery skipped: SMTP_PORT must be 465 or 587")
        return False
    username = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASSWORD")
    missing = [
        name
        for name, value in (
            ("SMTP_USER", username),
            ("SMTP_PASSWORD", password),
            ("EMAIL_TO or to_email", recipient),
        )
        if not value
    ]
    if missing:
        LOGGER.info("Email delivery skipped: missing %s", ", ".join(missing))
        return False
    if port not in {465, 587}:
        LOGGER.error("Email delivery skipped: SMTP_PORT must be 465 (SSL) or 587 (STARTTLS)")
        return False

    message = EmailMessage()
    message["Subject"] = f"{'[SAMPLE] ' if sample else ''}AI Security Daily Digest — {date_str}"
    message["From"] = username
    message["To"] = recipient
    message.set_content(markdown)
    message.add_alternative(_markdown_to_html(markdown), subtype="html")

    stage = "SMTP connection/TLS negotiation"
    try:
        if port == 465:
            with smtplib.SMTP_SSL(
                host, port, timeout=20, context=ssl.create_default_context()
            ) as server:
                stage = "SMTP authentication"
                server.login(username, password)
                stage = "sending the message"
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as server:
                server.ehlo()
                stage = "STARTTLS negotiation"
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
                stage = "SMTP authentication"
                server.login(username, password)
                stage = "sending the message"
                server.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError) as error:
        LOGGER.error(
            "Email delivery failed during %s (%s): %s",
            stage,
            type(error).__name__,
            error,
        )
        return False
    LOGGER.info("Digest email sent to %s", recipient)
    return True


def deliver_digest(
    output_path: str | Path,
    markdown: str,
    config_path: str = "config.yaml",
) -> None:
    with Path(config_path).open(encoding="utf-8") as file:
        config = yaml.safe_load(file)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8")

    send_email_digest(path.stem, markdown)
    webhook_url = os.getenv("WEBHOOK_URL")
    if not webhook_url:
        LOGGER.info("Digest saved locally at %s; no webhook configured", path)
        return
    is_discord = "discord.com" in webhook_url.lower()
    content = markdown
    if is_discord and len(content) >= 1900:
        content = content[:1890].rstrip() + "\n…"
    payload = {"content" if is_discord else "text": content}
    response = httpx.post(
        webhook_url,
        json=payload,
        timeout=config["pipeline"]["request_timeout_seconds"],
    )
    response.raise_for_status()
    LOGGER.info("Digest delivered to configured webhook")
