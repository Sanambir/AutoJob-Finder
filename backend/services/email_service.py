"""
Outgoing email: one SMTP helper plus the HTML for each message type.

Every value that comes from users, job boards or the AI is passed through
html.escape before it goes into a template, and links are limited to http(s).
"""
import html
import logging
import smtplib
import ssl
from email.mime.text import MIMEText
from typing import Iterable, List, Tuple
from urllib.parse import urlparse

from config import (
    FRONTEND_URL, SMTP_EMAIL, SMTP_FROM_EMAIL, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT,
)

logger = logging.getLogger(__name__)

_SMTP_TIMEOUT = 10  # seconds


# ── Transport ─────────────────────────────────────────────────────────────────

def smtp_configured() -> bool:
    return bool(SMTP_EMAIL and SMTP_PASSWORD)


def _one_line(value: str) -> str:
    """Strip CR/LF so user-supplied text cannot inject extra mail headers."""
    return " ".join(str(value).splitlines()).strip()


def send_email(to: str, subject: str, html_body: str) -> bool:
    """Send an HTML email (blocking; call via asyncio.to_thread from async code).

    Returns False when SMTP is not configured. Raises on SMTP errors so the
    caller can decide how to record the failure.
    """
    if not smtp_configured():
        logger.warning("SMTP not configured; not sending '%s' to %s", subject, to)
        return False

    msg = MIMEText(html_body, "html", "utf-8")
    msg["Subject"] = _one_line(subject)
    msg["From"]    = f"WorkfinderX <{SMTP_FROM_EMAIL}>"
    msg["To"]      = _one_line(to)

    if int(SMTP_PORT) == 465:
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx, timeout=_SMTP_TIMEOUT) as s:
            s.login(SMTP_EMAIL, SMTP_PASSWORD)
            s.sendmail(SMTP_FROM_EMAIL, [to], msg.as_string())
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=_SMTP_TIMEOUT) as s:
            s.ehlo()
            s.starttls(context=ssl.create_default_context())
            s.login(SMTP_EMAIL, SMTP_PASSWORD)
            s.sendmail(SMTP_FROM_EMAIL, [to], msg.as_string())
    return True


# ── Template helpers ──────────────────────────────────────────────────────────

def _e(value) -> str:
    return html.escape(str(value or ""), quote=True)


def _safe_url(url: str) -> str:
    """Return the URL only if it is http(s); anything else becomes empty."""
    try:
        parsed = urlparse(url or "")
    except ValueError:
        return ""
    return url if parsed.scheme in ("http", "https") and parsed.netloc else ""


def _layout(heading: str, inner_html: str) -> str:
    return f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"></head>
<body style="margin:0;padding:0;background:#0a0a0a;font-family:'Helvetica Neue',Arial,sans-serif;">
  <div style="max-width:600px;margin:40px auto;background:#111111;border-radius:16px;
              border:1px solid rgba(255,255,255,0.08);padding:32px;color:#e5e2e1;">
    <p style="margin:0 0 4px;font-size:15px;font-weight:700;color:#ffffff;">WorkfinderX</p>
    <h2 style="margin:0 0 20px;font-size:20px;color:#ffffff;">{heading}</h2>
    {inner_html}
  </div>
</body></html>"""


def _button(url: str, label: str) -> str:
    url = _safe_url(url)
    if not url:
        return ""
    return (
        f'<a href="{_e(url)}" style="display:inline-block;background:#ffffff;color:#111111;'
        f'font-weight:700;font-size:13px;padding:10px 20px;border-radius:10px;'
        f'text-decoration:none;margin-right:8px;">{_e(label)}</a>'
    )


# ── Account emails (background tasks: log failures, never raise) ─────────────

def send_verification_email(recipient_email: str, name: str, raw_token: str) -> None:
    verify_url = f"{FRONTEND_URL}/verify?token={raw_token}"
    body = _layout("Verify your email", f"""
      <p style="color:#999;font-size:14px;margin:0 0 24px">Hi {_e(name)}, click the button below to verify your WorkfinderX account.</p>
      <p style="margin:0 0 24px">{_button(verify_url, "Verify Email")}</p>
      <p style="color:#555;font-size:11px;margin:0">Or copy this link: <span style="word-break:break-all;color:#888">{_e(verify_url)}</span></p>
    """)
    try:
        send_email(recipient_email, "WorkfinderX: verify your email", body)
        logger.info("Verification email sent to %s", recipient_email)
    except Exception as e:
        logger.error("Failed to send verification email to %s: %s", recipient_email, e)


def send_reset_email(recipient_email: str, code: str) -> None:
    body = _layout("Password reset", f"""
      <p style="color:#999;font-size:14px;margin:0 0 24px">Use this code to reset your WorkfinderX password. It expires in 15 minutes.</p>
      <div style="background:#1a1a1a;border-radius:12px;padding:24px;text-align:center;margin-bottom:24px">
        <span style="font-size:32px;font-weight:800;letter-spacing:6px;color:white">{_e(code)}</span>
      </div>
      <p style="color:#555;font-size:11px;margin:0">If you didn't request this, ignore this email.</p>
    """)
    try:
        send_email(recipient_email, "WorkfinderX: password reset code", body)
        logger.info("Password reset email sent to %s", recipient_email)
    except Exception as e:
        logger.error("Failed to send reset email to %s: %s", recipient_email, e)


def send_deadline_reminder(recipient_email: str, name: str, jobs: Iterable[Tuple[str, str]]) -> None:
    jobs = list(jobs)
    items = "".join(f"<li>{_e(title)} at {_e(company)}</li>" for title, company in jobs)
    body = _layout("Application deadline tomorrow", f"""
      <p style="color:#999;font-size:14px;margin:0 0 16px">Hi {_e(name)}, these applications are due tomorrow:</p>
      <ul style="font-size:14px;color:#ccc;line-height:1.7;margin:0 0 24px">{items}</ul>
      <p style="margin:0">{_button(f"{FRONTEND_URL}/board", "Open WorkfinderX")}</p>
    """)
    try:
        send_email(recipient_email, f"WorkfinderX: {len(jobs)} application deadline(s) tomorrow", body)
        logger.info("Deadline reminder sent to %s", recipient_email)
    except Exception as e:
        logger.error("Failed to send deadline reminder to %s: %s", recipient_email, e)


# ── Match digest (one email per search) ──────────────────────────────────────

def _score_color(score: int) -> str:
    if score >= 75:
        return "#34d399"
    if score >= 50:
        return "#fbbf24"
    return "#f87171"


def send_match_digest(recipient_email: str, name: str, search_label: str, matches: List[dict]) -> bool:
    """Email one summary of every job that met the user's threshold.

    Each match dict needs: title, company, url, score, reasoning, missing_skills.
    Returns False when SMTP is not configured; raises on SMTP errors.
    """
    rows = []
    for m in matches:
        missing = ", ".join(str(s) for s in (m.get("missing_skills") or [])[:6])
        missing_html = (
            f'<p style="margin:6px 0 0;font-size:12px;color:#f87171;">Missing: {_e(missing)}</p>'
            if missing else ""
        )
        rows.append(f"""
      <div style="background:#1a1a1a;border-radius:12px;padding:16px 20px;margin-bottom:12px;
                  border-left:3px solid {_score_color(m["score"])};">
        <p style="margin:0;font-size:15px;font-weight:700;color:#ffffff;">
          <span style="color:{_score_color(m["score"])};">{int(m["score"])}%</span>
          &nbsp;{_e(m.get("title"))}
        </p>
        <p style="margin:2px 0 8px;font-size:13px;color:rgba(255,255,255,0.5);">{_e(m.get("company"))}</p>
        <p style="margin:0;font-size:13px;color:#c9c9c9;line-height:1.6;">{_e(m.get("reasoning"))}</p>
        {missing_html}
        <p style="margin:12px 0 0;">{_button(m.get("url", ""), "View posting")}</p>
      </div>""")

    label = search_label.strip() or "your resume"
    count = len(matches)
    body = _layout(f"{count} new match{'es' if count != 1 else ''} for {_e(label)}", f"""
      <p style="color:#999;font-size:14px;margin:0 0 20px">Hi {_e(name)}, these jobs scored at or above your match threshold.
      Open a job in WorkfinderX to generate a tailored cover letter and resume suggestions.</p>
      {"".join(rows)}
      <p style="margin:20px 0 0">{_button(f"{FRONTEND_URL}/feed", "Open WorkfinderX")}</p>
    """)
    subject = f"WorkfinderX: {count} new match{'es' if count != 1 else ''} for {label}"
    return send_email(recipient_email, subject[:150], body)
