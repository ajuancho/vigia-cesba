"""Matching de normas contra alertas + envío de notificaciones.

`match_alertas` corre tras cada ingesta (y por beat). Para cada alerta activa
busca normas que matcheen su keyword (FTS español) y sector opcional, que no
estén ya registradas en `alerta_match`, las inserta, y agrupa los matches
nuevos por email de usuario para mandar un digest.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from sqlalchemy import text

from vigia_shared.db import session_scope
from vigia_shared.fuentes import fuentes_sql
from vigia_workers.celery_app import celery_app
from vigia_workers.notifications import render_digest, send_email
from vigia_workers.persistence import run_async

log = logging.getLogger(__name__)


# Máximo de normas listadas en un digest (el resto se resume como "y N más").
_DIGEST_MAX_ITEMS = 50
# Matches pendientes más viejos que esto no se reintentan (evita reenviar para
# siempre si el SMTP queda roto, y que al arreglarlo llegue un digest gigante).
_RETRY_DAYS = 3


async def _match_all(notify: bool = True) -> dict[str, Any]:
    """Matchea normas contra alertas activas y manda los digests pendientes.

    Los matches nuevos se insertan con ``notified=false`` y se marcan como
    notificados recién cuando el email salió: si el SMTP falla, se reintentan
    en la corrida siguiente (hasta `_RETRY_DAYS`).

    `notify=False` (backfills): registra los matches con notified=true SIN
    mandar digests — sin esto, el primer backfill de una fuente nueva spamea
    a los usuarios con miles de normas viejas. Runbook de fuente nueva:
    backfill → `_match_all(notify=False)` → recién ahí habilitar el beat.
    """
    new_total = 0

    # 1) Insertar matches nuevos (transacción propia).
    async with session_scope() as session:
        alertas = (
            await session.execute(
                text(
                    """
                    SELECT a.id, a.keywords, a.sectores, a.fuentes, a.anchor_at
                    FROM alerta a
                    WHERE a.activa = true
                    """
                )
            )
        ).all()

        for a in alertas:
            # OR entre keywords: una tsquery por keyword unidas con '||'.
            params: dict[str, Any] = {"aid": a.id, "anchor": a.anchor_at}
            ts_parts = []
            for i, kw in enumerate(a.keywords or []):
                ts_parts.append(f"plainto_tsquery('spanish', :kw{i})")
                params[f"kw{i}"] = kw
            if not ts_parts:  # alerta sin keywords → nada que matchear
                continue
            ts_expr = " || ".join(ts_parts)

            # OR entre sectores (lista vacía = cualquier sector).
            sector_clause = ""
            if a.sectores:
                sector_clause = "AND n.sector = ANY(:sectores)"
                params["sectores"] = a.sectores

            # Fuentes (Boletín / Legislatura); lista vacía = todas.
            fuente_cond = fuentes_sql(a.fuentes or [], alias="n")
            fuente_clause = f"AND {fuente_cond}" if fuente_cond else ""

            inserted = (
                await session.execute(
                    text(
                        f"""
                        INSERT INTO alerta_match (alerta_id, norma_id, notified)
                        SELECT :aid, n.id, false
                        FROM norma n
                        WHERE n.search_vector @@ ({ts_expr})
                          {sector_clause}
                          {fuente_clause}
                          AND n.ingested_at >= :anchor
                          AND NOT EXISTS (
                              SELECT 1 FROM alerta_match m
                              WHERE m.alerta_id = :aid AND m.norma_id = n.id
                          )
                        RETURNING norma_id
                        """
                    ),
                    params,
                )
            ).all()

            if not inserted:
                continue
            new_total += len(inserted)
            await session.execute(
                text("UPDATE alerta SET last_match_at = now() WHERE id = :aid"), {"aid": a.id}
            )

        if not notify:
            await session.execute(text("UPDATE alerta_match SET notified = true WHERE notified = false"))
            return {"new_matches": new_total, "emails": 0, "notify": notify}

        # Pendientes que no se van a notificar: alerta inactiva, sin usuario/email,
        # o demasiado viejos para reintentar.
        await session.execute(
            text(
                """
                UPDATE alerta_match m SET notified = true
                FROM alerta a LEFT JOIN app_user u ON u.id = a.user_id
                WHERE m.alerta_id = a.id AND m.notified = false
                  AND (a.activa = false OR u.email IS NULL
                       OR m.matched_at < now() - make_interval(days => :dias))
                """
            ),
            {"dias": _RETRY_DAYS},
        )

    # 2) Armar un digest por email con TODOS los pendientes (nuevos + reintentos).
    async with session_scope() as session:
        pendientes = (
            await session.execute(
                text(
                    """
                    SELECT m.id AS match_id, u.email, w.name AS ws_name, a.keywords,
                           n.id, n.tipo, n.numero, n.titulo
                    FROM alerta_match m
                    JOIN alerta a ON a.id = m.alerta_id
                    JOIN workspace w ON w.id = a.workspace_id
                    JOIN app_user u ON u.id = a.user_id
                    JOIN norma n ON n.id = m.norma_id
                    WHERE m.notified = false
                    ORDER BY m.matched_at DESC, m.id DESC
                    """
                )
            )
        ).all()

    # email -> {"ws_name", "items", "match_ids"}
    digests: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"ws_name": "", "items": [], "match_ids": []}
    )
    for r in pendientes:
        d = digests[r.email]
        d["ws_name"] = d["ws_name"] or r.ws_name
        d["match_ids"].append(r.match_id)
        d["items"].append({
            "id": r.id, "keyword": ", ".join(r.keywords or []), "tipo": r.tipo,
            "numero": r.numero, "titulo": r.titulo,
        })

    # 3) Enviar (fuera de transacción) y marcar solo lo que salió.
    sent = failed = 0
    for email, d in digests.items():
        items = d["items"]
        visibles, extra = items[:_DIGEST_MAX_ITEMS], max(0, len(items) - _DIGEST_MAX_ITEMS)
        subject = (
            "Monitor Normativo — 1 novedad para tus alertas"
            if len(items) == 1
            else f"Monitor Normativo — {len(items)} novedades para tus alertas"
        )
        res = send_email(to=email, subject=subject, html=render_digest(d["ws_name"], visibles, extra))
        if res.get("error"):  # se reintenta en la próxima corrida
            failed += 1
            continue
        # "sent" o "skipped" (sin backend de email configurado): no hay nada que reintentar.
        sent += 1 if res.get("sent") else 0
        async with session_scope() as session:
            await session.execute(
                text("UPDATE alerta_match SET notified = true WHERE id = ANY(:ids)"),
                {"ids": d["match_ids"]},
            )

    result = {"new_matches": new_total, "emails": sent, "email_errors": failed, "notify": notify}
    log.info("match_alertas: %s", result)
    return result


@celery_app.task(name="vigia_workers.alerts.match_alertas")
def match_alertas(notify: bool = True) -> dict[str, Any]:
    return run_async(_match_all(notify=notify))
