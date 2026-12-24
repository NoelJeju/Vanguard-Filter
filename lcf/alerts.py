"""Email alerts to an accountability partner / parent. Optional; silent if not configured."""
import smtplib
import threading
import time
from email.message import EmailMessage

from . import config

_last_sent: dict = {}
_MIN_GAP = 600  # seconds between identical alerts


def configured(s=None) -> bool:
    a = (s or config.load())["alerts"]
    return bool(a.get("email_to") and a.get("smtp_host"))


def _send(a, subject, body):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = a.get("smtp_from") or a.get("smtp_user") or a["email_to"]
    msg["To"] = a["email_to"]
    msg.set_content(body)
    with smtplib.SMTP(a["smtp_host"], int(a.get("smtp_port") or 587), timeout=20) as smtp:
        try:
            smtp.starttls()
        except smtplib.SMTPException:
            pass
        if a.get("smtp_user"):
            smtp.login(a["smtp_user"], a.get("smtp_password", ""))
        smtp.send_message(msg)


def notify(subject: str, body: str, force: bool = False) -> bool:
    s = config.load()
    if not configured(s):
        return False
    now = time.time()
    if not force and now - _last_sent.get(subject, 0) < _MIN_GAP:
        return False
    _last_sent[subject] = now

    def run():
        try:
            _send(s["alerts"], subject, body)
        except Exception as e:  # never let alerting break the service
            print(f"[alerts] send failed: {e}")

    threading.Thread(target=run, daemon=True).start()
    return True
