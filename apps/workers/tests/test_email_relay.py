"""Cliente del relay de email (vigia_shared.email_relay)."""
from __future__ import annotations

import base64

import httpx

from vigia_shared import email_relay


class _Resp:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data
        self.text = str(data)

    def json(self):
        return self._data


def _setup(monkeypatch, resp):
    llamadas = []
    monkeypatch.setattr(email_relay, "EMAIL_RELAY_URL", "https://web.test/api/internal/email")
    monkeypatch.setattr(email_relay, "EMAIL_RELAY_SECRET", "s3creto")

    def fake_post(url, *, headers, json, timeout):
        llamadas.append((url, headers, json))
        if isinstance(resp, Exception):
            raise resp
        return resp

    monkeypatch.setattr(email_relay.httpx, "post", fake_post)
    return llamadas


def test_envia_con_bearer_y_adjuntos_en_base64(monkeypatch):
    llamadas = _setup(monkeypatch, _Resp(200, {"sent": True, "id": "<m1>"}))
    res = email_relay.send_via_relay(
        to="a@x.com", subject="Hola", html="<p>h</p>", adjuntos=[("r.csv", b"a,b\n1,2", "text/csv")],
    )
    assert res == {"sent": True, "to": "a@x.com", "id": "<m1>", "backend": "relay"}
    (url, headers, body), = llamadas
    assert url.endswith("/api/internal/email")
    assert headers["Authorization"] == "Bearer s3creto"
    assert body["to"] == "a@x.com" and body["subject"] == "Hola"
    (adj,) = body["attachments"]
    assert adj["filename"] == "r.csv" and adj["contentType"] == "text/csv"
    assert base64.b64decode(adj["content"]) == b"a,b\n1,2"


def test_error_http_se_reporta_sin_excepcion(monkeypatch):
    _setup(monkeypatch, _Resp(502, {"error": "smtp_fallo"}))
    res = email_relay.send_via_relay(to="a@x.com", subject="s", html="h")
    assert "error" in res and "502" in res["error"]


def test_error_de_red_se_reporta_sin_excepcion(monkeypatch):
    _setup(monkeypatch, httpx.ConnectError("sin red"))
    res = email_relay.send_via_relay(to="a@x.com", subject="s", html="h")
    assert "error" in res


def test_relay_enabled_requiere_url_y_secreto(monkeypatch):
    monkeypatch.setattr(email_relay, "EMAIL_RELAY_URL", "https://web.test/x")
    monkeypatch.setattr(email_relay, "EMAIL_RELAY_SECRET", "")
    assert not email_relay.relay_enabled()
    monkeypatch.setattr(email_relay, "EMAIL_RELAY_SECRET", "s")
    assert email_relay.relay_enabled()
