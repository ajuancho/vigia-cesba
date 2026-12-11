"""Flujo de envío de digests de alertas: solo se marca lo que efectivamente salió."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from vigia_workers import alerts


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeSession:
    def __init__(self, log, pendientes):
        self.log = log
        self.pendientes = pendientes

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        self.log.append((sql, params))
        if sql.startswith("SELECT a.id, a.keywords"):
            return _Result([])  # sin alertas activas: no hay matches nuevos
        if sql.startswith("SELECT m.id AS match_id"):
            return _Result(self.pendientes)
        return _Result([])


def _pendiente(match_id, email, norma_id):
    return SimpleNamespace(
        match_id=match_id, email=email, ws_name="WS", keywords=["agua"],
        id=norma_id, tipo="RESOLUCION", numero="1", titulo=f"Norma {norma_id}",
    )


def _run(monkeypatch, pendientes, send_results, notify=True):
    log: list = []
    enviados: list = []

    @asynccontextmanager
    async def fake_scope():
        yield _FakeSession(log, pendientes)

    def fake_send(*, to, subject, html, adjuntos=None):
        enviados.append((to, subject, html))
        return send_results[to]

    monkeypatch.setattr(alerts, "session_scope", fake_scope)
    monkeypatch.setattr(alerts, "send_email", fake_send)
    result = asyncio.run(alerts._match_all(notify=notify))
    marcados = [p["ids"] for sql, p in log if sql.startswith("UPDATE alerta_match SET notified = true WHERE id = ANY")]
    return result, enviados, marcados, log


def test_solo_marca_notificados_los_emails_que_salieron(monkeypatch):
    pendientes = [_pendiente(1, "ok@x.com", 10), _pendiente(2, "falla@x.com", 11), _pendiente(3, "ok@x.com", 12)]
    result, enviados, marcados, _ = _run(
        monkeypatch, pendientes,
        {"ok@x.com": {"sent": True}, "falla@x.com": {"error": "smtp caído"}},
    )
    assert sorted(to for to, _, _ in enviados) == ["falla@x.com", "ok@x.com"]
    assert marcados == [[1, 3]]  # el de falla@ queda pendiente para reintentar
    assert result["emails"] == 1 and result["email_errors"] == 1


def test_sin_backend_de_email_no_reintenta(monkeypatch):
    result, _, marcados, _ = _run(
        monkeypatch, [_pendiente(1, "a@x.com", 10)], {"a@x.com": {"skipped": True}},
    )
    assert marcados == [[1]]
    assert result["emails"] == 0 and result["email_errors"] == 0


def test_digest_largo_se_recorta(monkeypatch):
    n = alerts._DIGEST_MAX_ITEMS + 7
    pendientes = [_pendiente(i, "a@x.com", i) for i in range(n)]
    _, enviados, marcados, _ = _run(monkeypatch, pendientes, {"a@x.com": {"sent": True}})
    (_, subject, html), = enviados
    assert f"{n} novedades" in subject
    assert "Y 7 más" in html
    assert marcados == [list(range(n))]


def test_backfill_no_envia(monkeypatch):
    result, enviados, _, log = _run(monkeypatch, [_pendiente(1, "a@x.com", 10)], {}, notify=False)
    assert enviados == []
    assert any(sql == "UPDATE alerta_match SET notified = true WHERE notified = false" for sql, _ in log)
    assert result == {"new_matches": 0, "emails": 0, "notify": False}
