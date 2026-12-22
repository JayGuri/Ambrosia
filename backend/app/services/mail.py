"""Outgoing email over any SMTP relay (stdlib only). Used for password resets; off unless SMTP_HOST and MAIL_FROM are set."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings


def send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.mail_from, to, subject
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
        smtp.starttls(context=ssl.create_default_context())  # verifies the relay's certificate and hostname
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(msg)
