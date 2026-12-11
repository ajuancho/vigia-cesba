"""Los emails (digest + invitación) deben escapar texto controlable por
usuario/terceros (nombre de workspace, quién invita, títulos de normas scrapeados)
para no permitir inyección de HTML/links en el cliente de correo."""
from vigia_workers.notifications import render_digest, render_invitation


def test_render_digest_escapes_user_controlled_html():
    items = [
        {
            "id": 1,
            "keyword": "<script>",
            "tipo": "Ley",
            "numero": "27000",
            "titulo": '<img src=x onerror=alert(1)>',
        }
    ]
    out = render_digest("<b>Acme & Co</b>", items)
    assert "<script>" not in out
    assert "&lt;script&gt;" in out
    assert "<img src=x" not in out
    assert "&lt;img" in out
    assert "&lt;b&gt;Acme &amp; Co&lt;/b&gt;" in out
    # el link legítimo a la norma sigue intacto
    assert "/norma/1" in out


def test_render_digest_pluraliza_coincidencias():
    item = {"id": 1, "keyword": "minería", "tipo": "Ley", "numero": "27000", "titulo": "T"}
    assert "Se detectó 1 coincidencia con tus alertas" in render_digest("WS", [item])
    out = render_digest("WS", [item, {**item, "id": 2}])
    assert "Se detectaron 2 coincidencias con tus alertas" in out


def test_render_invitation_escapes_user_controlled_html():
    accept_url = "https://vigia.openarg.org/auth/invite?token=abc123"
    out = render_invitation(
        "<b>WS</b>", "<i>admin</i>", accept_url, invited_by="<script>x</script>"
    )
    assert "<script>x</script>" not in out
    assert "&lt;script&gt;" in out
    assert "&lt;b&gt;WS&lt;/b&gt;" in out
    assert "&lt;i&gt;admin&lt;/i&gt;" in out
    # el accept_url legítimo NO debe romperse
    assert accept_url in out


def _backend(monkeypatch, *, resend: str, smtp: bool, relay: bool = False):
    from vigia_workers import notifications as n

    usado = []
    monkeypatch.setattr(n, "relay_enabled", lambda: relay)
    monkeypatch.setattr(n, "send_via_relay", lambda **kw: usado.append("relay") or {"sent": True, "backend": "relay"})
    monkeypatch.setattr(n, "RESEND_API_KEY", resend)
    monkeypatch.setattr(n, "SMTP_HOST", "smtp.test" if smtp else "")
    monkeypatch.setattr(n, "SMTP_USER", "u@test" if smtp else "")
    monkeypatch.setattr(n, "SMTP_PASSWORD", "x" if smtp else "")
    monkeypatch.setattr(n, "_send_smtp", lambda **kw: usado.append("smtp") or {"sent": True})

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"id": "re_1"}

    monkeypatch.setattr(n.httpx, "post", lambda *a, **kw: usado.append("resend") or _Resp())
    res = n.send_email(to="a@test", subject="s", html="<p>h</p>")
    return usado, res


def test_resend_tiene_prioridad_sobre_smtp(monkeypatch):
    # Railway Hobby bloquea SMTP saliente: con key de Resend, nunca intentar SMTP.
    usado, res = _backend(monkeypatch, resend="re_key", smtp=True)
    assert usado == ["resend"] and res["backend"] == "resend"


def test_smtp_si_no_hay_resend(monkeypatch):
    usado, _ = _backend(monkeypatch, resend="", smtp=True)
    assert usado == ["smtp"]


def test_sin_backend_es_noop(monkeypatch):
    usado, res = _backend(monkeypatch, resend="", smtp=False)
    assert usado == [] and res["skipped"]


def test_relay_tiene_prioridad_sobre_todo(monkeypatch):
    usado, res = _backend(monkeypatch, resend="re_key", smtp=True, relay=True)
    assert usado == ["relay"] and res["backend"] == "relay"
