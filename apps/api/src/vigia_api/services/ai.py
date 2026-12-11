"""Cliente LLM para la API (análisis escrito de reportes).

Misma configuración por entorno que `vigia_workers.ai_resumen`:
``VIGIA_AI_PROVIDER`` = off | bedrock | anthropic | gemini (default off → no-op),
``AWS_REGION`` / ``AWS_BEDROCK_MODEL_HAIKU`` para Bedrock y
``VIGIA_AI_MODEL`` para la API directa de Anthropic o de Gemini
(Gemini lee la key de ``GEMINI_API_KEY``).
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

_PROVIDER = os.environ.get("VIGIA_AI_PROVIDER", "off").strip().lower()
_AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip() or "us-east-1"
_MODEL_BEDROCK = (
    os.environ.get("AWS_BEDROCK_MODEL_HAIKU", "us.anthropic.claude-haiku-4-5-20251001-v1:0").strip()
    or "us.anthropic.claude-haiku-4-5-20251001-v1:0"
)
_MODEL_ANTHROPIC = os.environ.get("VIGIA_AI_MODEL", "claude-haiku-4-5").strip() or "claude-haiku-4-5"
# Alias de Google que apunta siempre al Flash vigente (los ids con versión se deprecan seguido).
# El alias solo existe en la API v1beta (el SDK usa v1 por default): ver HttpOptions.
_MODEL_GEMINI = os.environ.get("VIGIA_AI_MODEL", "gemini-flash-latest").strip() or "gemini-flash-latest"
# Gemini cuenta el "thinking" dentro de max_output_tokens: margen para que no se coma la respuesta.
_GEMINI_THINKING_HEADROOM = 4096


def enabled() -> bool:
    """True si hay un proveedor LLM configurado."""
    return _PROVIDER in ("bedrock", "anthropic", "gemini")


def _make_client() -> tuple[object, str]:
    if _PROVIDER == "anthropic":
        from anthropic import AsyncAnthropic

        return AsyncAnthropic(timeout=90.0), _MODEL_ANTHROPIC
    from anthropic import AsyncAnthropicBedrock

    return AsyncAnthropicBedrock(aws_region=_AWS_REGION, timeout=90.0), _MODEL_BEDROCK


async def completar(*, system: str, prompt: str, max_tokens: int = 1200) -> str | None:
    """Una llamada de texto. Devuelve None si está apagado o si el proveedor falla."""
    if not enabled():
        return None
    if _PROVIDER == "gemini":
        return await _completar_gemini(system=system, prompt=prompt, max_tokens=max_tokens)
    client, model = _make_client()
    try:
        resp = await client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
    except Exception as exc:  # permisos, throttling, refusal, etc. -> degradar
        log.warning("análisis IA falló: %s", exc)
        return None
    out = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text").strip()
    return out or None


async def _completar_gemini(*, system: str, prompt: str, max_tokens: int) -> str | None:
    from google import genai
    from google.genai import types

    try:
        async with genai.Client(
            http_options=types.HttpOptions(
                api_version="v1beta",
                timeout=90_000,
                # 503 "high demand" y 429 son frecuentes y transitorios en Gemini.
                retry_options=types.HttpRetryOptions(attempts=4, initial_delay=2.0, max_delay=20.0),
            )
        ).aio as client:
            resp = await client.models.generate_content(
                model=_MODEL_GEMINI,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    max_output_tokens=max_tokens + _GEMINI_THINKING_HEADROOM,
                ),
            )
        out = (resp.text or "").strip()
    except Exception as exc:  # key inválida, cuota, bloqueo de seguridad, etc. -> degradar
        log.warning("análisis IA (gemini) falló: %s", exc)
        return None
    return out or None
