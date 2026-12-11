"""Cliente del relay de email (ruta `/api/internal/email` de la web en Vercel).

Railway Hobby bloquea el SMTP saliente, así que el worker y la API mandan el
mail por HTTPS a la web, que lo despacha por el SMTP propio del dominio.

Variables: ``EMAIL_RELAY_URL`` (p.ej. ``https://datos.nuevosbaires.com.ar/api/internal/email``)
y ``EMAIL_RELAY_SECRET`` (el mismo valor configurado en Vercel).
"""
from __future__ import annotations

import base64
import os

import httpx

EMAIL_RELAY_URL = os.environ.get("EMAIL_RELAY_URL", "").strip()
EMAIL_RELAY_SECRET = os.environ.get("EMAIL_RELAY_SECRET", "").strip()

# Adjunto: (nombre de archivo, bytes, media type "tipo/subtipo").
Adjunto = tuple[str, bytes, str]


def relay_enabled() -> bool:
    return bool(EMAIL_RELAY_URL and EMAIL_RELAY_SECRET)


def send_via_relay(
    *, to: str, subject: str, html: str, adjuntos: list[Adjunto] | None = None, timeout: float = 60.0
) -> dict:
    """Envía por el relay. Nunca levanta excepción: devuelve {"sent"} o {"error"}."""
    payload = {
        "to": to,
        "subject": subject,
        "html": html,
        "attachments": [
            {"filename": nombre, "content": base64.b64encode(data).decode(), "contentType": mime}
            for nombre, data, mime in adjuntos or []
        ],
    }
    try:
        resp = httpx.post(
            EMAIL_RELAY_URL,
            headers={"Authorization": f"Bearer {EMAIL_RELAY_SECRET}"},
            json=payload,
            timeout=timeout,
        )
        if resp.status_code != 200:
            try:
                detalle = resp.json()
            except ValueError:
                detalle = resp.text[:300]
            print(f"[email-relay] error {resp.status_code} enviando a {to}: {detalle}")
            return {"error": f"relay {resp.status_code}: {detalle}", "to": to}
        return {"sent": True, "to": to, "id": resp.json().get("id"), "backend": "relay"}
    except Exception as exc:
        print(f"[email-relay] error enviando a {to}: {exc!r}")
        return {"error": str(exc), "to": to}
