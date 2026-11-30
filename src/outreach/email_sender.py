# src/outreach/email_sender.py
"""Email delivery: 'simulation' (default, nothing leaves the machine) or 'real' (Brevo API or SMTP).
Real mode uses Brevo Transactional Email API when BREVO_API_KEY is set (needs BREVO_SENDER_EMAIL),
or SMTP when SMTP_USER / SMTP_PASSWORD are set (for Gmail: an App Password).
Set TEST_RECIPIENT_OVERRIDE to route every real email to your own inbox for demos.
"""
import logging
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any, Dict, Optional

import requests

from config.settings import settings

LOGGER = logging.getLogger(__name__)
BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"


def _result(status: str, notes: Optional[str] = None) -> Dict[str, Any]:
    return {"status": status, "sent_at": datetime.now(timezone.utc).isoformat(), "notes": notes}


def build_email(to_email: str, subject: str, body: str, signature: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = settings.SMTP_USER
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(f"{body}\n\n{signature}".strip())
    return msg


def _send_via_brevo(recipient: str, subject: str, body: str, signature: str) -> Optional[str]:
    """Send an email via Brevo v3 REST API. Returns error string on failure, or None on success."""
    if not settings.BREVO_SENDER_EMAIL:
        return "Real mode with BREVO_API_KEY requires BREVO_SENDER_EMAIL (verified sender in Brevo) in .env"

    sender: Dict[str, str] = {"email": settings.BREVO_SENDER_EMAIL}
    if settings.BREVO_SENDER_NAME:
        sender["name"] = settings.BREVO_SENDER_NAME

    payload = {
        "sender": sender,
        "to": [{"email": recipient}],
        "subject": subject,
        "textContent": f"{body}\n\n{signature}".strip(),
    }
    try:
        resp = requests.post(
            BREVO_SEND_URL,
            headers={
                "api-key": settings.BREVO_API_KEY,
                "accept": "application/json",
                "content-type": "application/json",
            },
            json=payload,
            timeout=20,
        )
        if not resp.ok:
            return f"Brevo API error ({resp.status_code}): {resp.text[:250]}"
    except requests.RequestException as e:
        return str(e)[:300]
    return None


def send_email(to_email: str, subject: str, body: str, mode: str = "simulation",
               signature: str = "") -> Dict[str, Any]:
    """Returns {'status': Simulated|Sent|Skipped|Failed, 'sent_at', 'notes'}."""
    if not to_email or to_email.strip().lower() in ("not found", "none", "null", ""):
        return _result("Skipped", "Recipient email unavailable ('Not Found')")

    if mode == "simulation":
        LOGGER.info("[SIMULATION] Email to %s | %s", to_email, subject)
        return _result("Simulated", "Simulation mode: email not actually sent")

    if mode != "real":
        return _result("Failed", f"Unknown sending mode '{mode}'")

    recipient = settings.TEST_RECIPIENT_OVERRIDE or to_email

    if settings.BREVO_API_KEY:
        err = _send_via_brevo(recipient, subject, body, signature)
        if err:
            LOGGER.error("Brevo email to %s failed: %s", recipient, err)
            return _result("Failed", err)
    else:
        if not (settings.SMTP_USER and settings.SMTP_PASSWORD):
            return _result("Failed", "Real mode requires BREVO_API_KEY or SMTP_USER and SMTP_PASSWORD in .env")
        try:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as server:
                server.starttls()
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                server.send_message(build_email(recipient, subject, body, signature))
        except (smtplib.SMTPException, OSError) as e:
            LOGGER.error("Email to %s failed: %s", recipient, e)
            return _result("Failed", str(e)[:300])

    note = f"Sent to test inbox {recipient} instead of {to_email}" if recipient != to_email else None
    LOGGER.info("[REAL] Email sent to %s | %s", recipient, subject)
    return _result("Sent", note)
