"""
Vercel Serverless Function — приём заявок с сайта DigitalWeb.

Что делает: принимает JSON из формы, проверяет данные и отправляет письмо
на digitalifoundry@gmail.com ОТ digitalifoundry@gmail.com (через SMTP Gmail).

Что нужно настроить (в Vercel → Settings → Environment Variables):
  GMAIL_APP_PASSWORD  — пароль приложения Gmail (16 символов)
  MAIL_TO             — digitalifoundry@gmail.com (по умолчанию)
  MAIL_FROM           — digitalifoundry@gmail.com (по умолчанию)

Как получить пароль приложения:
  1) Gmail → Настройки → Безопасность → включить двухэтапную проверку
  2) Google Аккаунты → Двухэтапная проверка → Пароли приложений → «Почта» → создать
  3) Скопировать 16-символьный пароль в переменную GMAIL_APP_PASSWORD
  4) Передеплоить проект

Запасной канал: если SMTP заблокирован, а в переменных есть RESEND_API_KEY,
письмо уйдёт через Resend (HTTPS API). Письмо всё равно придёт на почту.
"""

import os
import smtplib
import json
import base64
import ssl
import urllib.request
import urllib.error
from email.mime.text import MIMEText
from http.server import BaseHTTPRequestHandler

MAIL_TO = os.environ.get("MAIL_TO", "digitalifoundry@gmail.com")
MAIL_FROM = os.environ.get("MAIL_FROM", "digitalifoundry@gmail.com")
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
RESEND_KEY = os.environ.get("RESEND_API_KEY", "")


def cors():
    return {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Allow-Methods": "POST, OPTIONS",
    }


def build_text(d):
    return (
        "Новая заявка с сайта DigitalWeb\n\n"
        "Имя:      {name}\n"
        "Контакт:  {contact}\n"
        "Пакет:    {package}\n"
        "Страница: {page}\n"
        "Дата:     {date}\n\n"
        "Проект:\n{message}\n"
    ).format(
        name=d.get("name", ""),
        contact=d.get("contact", ""),
        package=d.get("package", ""),
        page=d.get("page", ""),
        date=d.get("date", ""),
        message=d.get("message", ""),
    )


def send_smtp(subject, body, reply_to):
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = MAIL_FROM
    msg["To"] = MAIL_TO
    msg["Reply-To"] = reply_to or MAIL_FROM
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
        s.ehlo()
        s.starttls(context=ssl.create_default_context())
        s.ehlo()
        s.login(MAIL_FROM, APP_PASSWORD)
        s.send_message(msg)


def send_resend(subject, body, reply_to):
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps({
            "from": MAIL_FROM,
            "to": [MAIL_TO],
            "subject": subject,
            "text": body,
            "reply_to": reply_to or MAIL_FROM,
        }).encode("utf-8"),
        headers={"Authorization": "Bearer " + RESEND_KEY, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status


def process(d):
    name = (d.get("name") or "").strip()
    contact = (d.get("contact") or "").strip()
    message = (d.get("message") or "").strip()

    if len(name) < 2 or len(contact) < 5 or len(message) < 10:
        return 422, {"ok": False, "error": "not enough data"}

    subject = "Новая заявка с сайта DigitalWeb — " + name
    body = build_text(d)
    reply_to = contact if "@" in contact and " " not in contact else MAIL_FROM

    if APP_PASSWORD:
        try:
            send_smtp(subject, body, reply_to)
            return 200, {"ok": True, "channel": "smtp"}
        except Exception as e:
            last_error = "smtp: " + str(e)[:200]
    else:
        last_error = "GMAIL_APP_PASSWORD не задан"

    if RESEND_KEY:
        try:
            send_resend(subject, body, reply_to)
            return 200, {"ok": True, "channel": "resend"}
        except Exception as e:
            last_error += " | resend: " + str(e)[:200]

    return 500, {"ok": False, "error": last_error}


class handler(BaseHTTPRequestHandler):
    def send_json(self, status, payload=None):
        body = b"" if status == 204 or payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        for key, value in cors().items():
            self.send_header(key, value)
        if body:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_json(204)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b""
            data = json.loads(raw or b"{}")
            if not isinstance(data, dict):
                raise ValueError("object expected")
        except Exception:
            self.send_json(400, {"ok": False, "error": "bad json"})
            return

        status, payload = process(data)
        self.send_json(status, payload)
