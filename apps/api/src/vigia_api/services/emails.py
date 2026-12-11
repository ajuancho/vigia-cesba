"""Emails transaccionales de la API (invitaciones) vía relay, Resend o SMTP.

Mismo patrón que vigia_workers.notifications: relay (Vercel) si está configurado, si no Resend, si no SMTP, si no no-op limpio
(la key vive solo en el entorno, nunca en el repo). El envío es best-effort:
una invitación se crea igual aunque el email falle — el link compartible por
WhatsApp/copia es el camino principal.
"""
from __future__ import annotations

import asyncio
import os
import smtplib
from email.message import EmailMessage
from email.utils import parseaddr

import httpx

from vigia_shared.email_marca import invitacion
from vigia_shared.email_relay import relay_enabled, send_via_relay

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
ALERTS_FROM_EMAIL = os.environ.get("ALERTS_FROM_EMAIL", "Monitor Normativo · nuevosBAires <contacto@nuevosbaires.com.ar>")
WEB_BASE_URL = os.environ.get("WEB_BASE_URL", "https://nuevosbaires.com.ar").rstrip("/")
RESEND_URL = "https://api.resend.com/emails"

# SMTP (mismas variables que el worker). Solo si no hay RESEND_API_KEY (Railway Hobby bloquea SMTP).
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")


def _smtp_enabled() -> bool:
    return bool(SMTP_HOST and SMTP_USER and SMTP_PASSWORD)


def _send_smtp(*, to: str, subject: str, html: str) -> dict:
    """Envía via SMTP con STARTTLS (bloqueante: llamarlo en un thread)."""
    msg = EmailMessage()
    msg["Subject"] = subject
    display_name, _ = parseaddr(ALERTS_FROM_EMAIL)
    msg["From"] = f"{display_name} <{SMTP_USER}>" if display_name else SMTP_USER
    msg["To"] = to
    msg.set_content("Tu cliente no soporta HTML. Abrí el monitor en " + WEB_BASE_URL)
    msg.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
        return {"sent": True, "to": to, "backend": "smtp"}
    except Exception as exc:
        print(f"[emails] error SMTP a {to}: {exc!r}")
        return {"error": str(exc), "to": to}


def invite_accept_url(token: str) -> str:
    return f"{WEB_BASE_URL}/auth/invite?token={token}"


def render_invitation(
    workspace_name: str, role: str, accept_url: str, invited_by: str | None = None
) -> str:
    return invitacion(web_base_url=WEB_BASE_URL, workspace_name=workspace_name, role=role,
                      accept_url=accept_url, invited_by=invited_by)


async def send_invitation_email(
    *, to: str, workspace_name: str, role: str, token: str, invited_by: str | None = None
) -> dict:
    """Manda el email de invitación (Relay > Resend > SMTP > no-op); nunca levanta excepción."""
    accept_url = invite_accept_url(token)
    subject = f"Te invitaron a {workspace_name} en el Monitor Normativo"
    if relay_enabled():
        html = render_invitation(workspace_name, role, accept_url, invited_by)
        return await asyncio.to_thread(send_via_relay, to=to, subject=subject, html=html, timeout=30.0)
    if not RESEND_API_KEY and _smtp_enabled():
        html = render_invitation(workspace_name, role, accept_url, invited_by)
        return await asyncio.to_thread(_send_smtp, to=to, subject=subject, html=html)
    if not RESEND_API_KEY:
        print(f"[emails] (sin backend de email) invitación a {to} para {workspace_name}")
        return {"skipped": True, "to": to}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                RESEND_URL,
                headers={"Authorization": f"Bearer {RESEND_API_KEY}"},
                json={
                    "from": ALERTS_FROM_EMAIL,
                    "to": [to],
                    "subject": subject,
                    "html": render_invitation(workspace_name, role, accept_url, invited_by),
                },
            )
            resp.raise_for_status()
            return {"sent": True, "to": to, "id": resp.json().get("id")}
    except Exception as exc:
        print(f"[emails] error enviando invitación a {to}: {exc!r}")
        return {"error": str(exc), "to": to}
