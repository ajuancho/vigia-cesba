# Vigía — Plan de trabajo pendiente

Estado al 2026-06-11: **Fases 0–4 + expansión multi-fuente DESPLEGADAS EN
PRODUCCIÓN**, más el primer pedazo de la Fase 5 IA — **`resumen_ia` por Bedrock,
también vivo** (ver §5). Lo que sigue, en orden sugerido:

---

## 0. Expansión multi-fuente — ✅ DESPLEGADA (2026-06-11)

8 fuentes vivas en prod (verificado vía `/health/sources`, todas `ok`):
InfoLEG + HCDN proyectos (previas) + **BORA 1ª** (108 normas, frescura del
día — "esta semana" pasó de 0 a 110), **BCRA Comunicaciones** (300, hasta
A8445), **bicameral DNU** (228 dictaminados + 709 sin_tratamiento: el
tracker dejó de decir 1187 pendientes/0/0), **movimientos HCDN** (19.807
proyectos con estado real), **consultas públicas** (72 — ojo: la paginación
de DemocracyOS es 0-indexed), **BORA 2ª → Radar societario** (300 avisos,
FTS por razón social). Migraciones 0004/0005 aplicadas. Emails Resend
activos (dominio openarg.org verificado, key en el `.env` del EC2). Free
trial + cartel de membresía vivos.

Beat (ART): infoleg 03:00 · reconcile 04:30 · BORA 1ª 07:00+12:00 · HCDN
08:00/08:30 · bicameral 09:30 · BORA 2ª 10:30 · consultas 12:00 · BCRA
20:30 · match-alertas :15 · check-sources cada 6 h.

**Pospuesto con motivo**: Senado (sin export estructurado de proyectos /
sanciones — los JSON de DatosAbiertos son administrativos; HCDN ya cubre
proyectos vía `exp_senado` y las sanciones llegan por BORA). ENRE/ENARGAS
(fusionados en ENREGE: sus resoluciones ya entran por BORA 1ª con organismo —
medir cobertura en prod antes de invertir en scraper del espejo CAMMESA).
UIF (requiere credenciales). Alertas sobre avisos societarios (extender el
matcher — fase posterior).

---

## 1. Google OAuth — ✅ ACTIVADO (2026-06-10)

Login con Google **vivo en producción**: OAuth client creado por el usuario
(proyecto GCP, redirect `https://vigia.openarg.org/api/auth/callback/google`),
env vars en Vercel (`AUTH_GOOGLE_ID/SECRET`, `AUTH_SECRET`, `AUTH_ENABLED`,
`NEXT_PUBLIC_AUTH_ENABLED`), API del EC2 en modo gated (`AUTH_ENABLED=true`).
Verificado: provider Google registrado en NextAuth, 401 sin token en
`/workspaces`, datos públicos intactos.

**Pendiente de validación humana:** completar un login real (necesita una
cuenta Google interactiva) → onboarding → alerta persistente → invitación.
Si el login falla con un error de `headers()`: es el known issue de NextAuth
v5-beta + Next 16 → bumpear `next-auth` (documentado en `../investarg`).

---

## 2. Emails de alertas (Resend) — ✅ LISTO salvo cargar la key en el EC2

**Dominio `openarg.org` VERIFICADO en Resend (2026-06-10)**: DKIM
(`resend._domainkey`) + SPF (MX/TXT en `send.openarg.org`) cargados en
Route53. Digest de alertas con links al detalle; emails de invitación a
workspaces al crearlas. La key NO está en el repo (a propósito) — al
desplegar, en el EC2:

```bash
# agregar a ~/vigia/.env.production Y ~/vigia/.env (la key la tiene el usuario):
RESEND_API_KEY=<la key de Resend>
ALERTS_FROM_EMAIL=Vigía <alertas@openarg.org>
WEB_BASE_URL=https://vigia.openarg.org
# opcional, avisos de fuentes caídas/estancadas:
OPS_ALERT_EMAIL=devops@colossuslab.org
```

→ restart api + worker. Probar: crear alerta con keyword frecuente → correr
`match_alertas` → revisar inbox.

---

## 3. Backups de la base (S3) — ✅ DESPLEGADO (2026-06-12)

Dump diario a `s3://vigia-backups/` (~80 MB gz), 06:00 ART por cron del host
(`infra/backup-db.sh`), retención 30 días por lifecycle. Instance profile
`vigia-ec2` con **solo `s3:PutObject`** (write-only: la caja no puede leer ni
borrar backups). Primer backup verificado (contenido SQL válido + write-only
comprobado con AccessDenied desde el host). Runbook completo, incluido el
restore, en `infra/DEPLOY.md § Backups`.

## 4. Hardening menor

- `SENTRY_DSN` (API + workers ya lo soportan; web requiere agregar @sentry/nextjs).
- ✅ AMI del EC2 (2026-06-12): `ami-0f2f0431afb91178a` ("vigia-production-2026-06-12"),
  creada sin reboot post-setup completo (docker, caddy, cron de backups, instance
  profile). Para los datos manda el dump S3 (§3); la AMI recupera la *config* de la
  caja: lanzar desde la imagen + re-asociar la EIP. Rehacerla tras cambios grandes del host.
- ✅ Página `/legal` (términos y privacidad, 2026-06-12): estática, tema OpenArg,
  linkeada desde footer y signin. Reforzada para cumplimiento Ley 25.326 (ver §7).
- Considerar staging si el producto suma usuarios reales.

## 5. Fase 5 — IA (parcial: `resumen_ia` ✅ desplegado · resto diferido)

**`resumen_ia` YA ESTÁ VIVO EN PROD** (2026-06-11, commits 218320d + 399b3a8). El
resto de la Fase 5 (impacto / NER / embeddings) sigue diferido a propósito hasta
validar la plataforma con usuarios: el feed con jerarquía heurística funciona
bien y eso es refinamiento, no necesidad.

### ✅ `resumen_ia` — desplegado (2026-06-11)

Resúmenes en lenguaje claro por norma (campo `resumen_ia`, mostrado como
"Análisis automático" en el detalle y preferido en feed/búsqueda). Resuelve además
el problema de que el BORA trae como "sumario" solo el código GDE del documento
(p.ej. `RESOL-2026-276-APN-INASE#MEC`): ahora se baja el detalle del aviso y el
`resumen` pasa a ser el texto real del BO (excerpt), y el `resumen_ia` la síntesis.

Implementación en `apps/workers/src/vigia_workers/ai_resumen.py`:
- **AWS Bedrock** vía `anthropic[bedrock]` (`AsyncAnthropicBedrock`) — NO el boto3
  crudo + Converse de OpenArg, pero mismo backend / región / modelo.
- Modelo `us.anthropic.claude-haiku-4-5-20251001-v1:0` (**perfil de inferencia**;
  el id pelado `anthropic.claude-…` NO admite on-demand → ValidationException).
- Opt-in por `VIGIA_AI_PROVIDER` (off | bedrock | anthropic | gemini, default off).
  Resiliente: cualquier error → `None`, nunca rompe la ingesta. El upsert preserva
  `resumen_ia` con COALESCE para no pisarlo en re-ingestas.
- **Acceso AWS: usuario IAM `vigia-bedrock`** con policy mínima `bedrock:InvokeModel`
  sobre el perfil Haiku; keys en `~/vigia/.env.production` del EC2 (NO instance
  profile — ver nota de infra abajo).
- Alcance: **solo BORA, ingesta nueva** (sin backfill). 42/50 normas de hoy ya con
  `resumen_ia`; de acá en más lo hace el beat. Las que el BO trae con sumario
  humano real no lo necesitan.

**Pendiente de `resumen_ia`:** backfill histórico (por lotes, empezando por lo
reciente) · extenderlo a InfoLEG (donde haya `texto_resumido`) · idealmente
unificarlo con `impacto` en una sola pasada para no pagar dos llamadas.

**(`resumen_ia` ya usa Bedrock — ver arriba; lo de abajo aplica al resto:
`impacto` / NER / embeddings.)**

**Vía: AWS Bedrock, calcando OpenArg** (verificado en
`../Open Arg/openarg_backend/src/app/infrastructure/adapters/llm/bedrock_llm_adapter.py`):
boto3 → `bedrock-runtime` con Converse API, región us-east-1, modelo
`us.anthropic.claude-haiku-4-5-20251001-v1:0`. La cuenta del lab ya
tiene acceso a los modelos porque OpenArg los usa. Sin API keys: IAM puro,
los datos no salen de la cuenta.

**Orden de implementación sugerido (por valor):**
1. **`impacto`** (alto/medio/bajo): task post-ingesta (~13:30 ART, después de
   todas las fuentes) que toma las normas del día con `impacto IS NULL`. Refina
   el split destacado/trámite de `vigia_shared/relevancia.py` (la heurística
   regex queda de fallback) y alimenta el filtro de impacto que ya existe en API
   + UI. Ideal: calcularlo en la **misma pasada** que `resumen_ia` (mismo prompt,
   una sola llamada) para no pagar dos veces — hoy `resumen_ia` corre solo en la
   ingesta BORA, así que esto implica unificarlos en la task post-ingesta.
2. **NER (`entidades`)**: empresas/organismos/leyes citadas → habilita
   "seguir a una empresa" cruzando normas + avisos societarios + BCRA.
3. **Embeddings pgvector** (extensión ya instalada; OpenArg tiene
   `BedrockEmbeddingAdapter` para calcar): búsqueda semántica + alertas
   semánticas (más allá del keyword FTS).

**Infra**: el acceso a Bedrock ya está resuelto para `resumen_ia` vía el usuario
IAM `vigia-bedrock` (keys en `.env.production`). Pendiente: instance profile para
el EC2 `vigia-production` con `s3:PutObject` para los backups (§3) — y, si se
quiere, migrar el acceso Bedrock de keys a ese rol (un solo profile para ambos).

**Costo estimado**: ~200 normas/día × ~1.5k tokens con Haiku 4.5 ≈ $5-10/mes.
Backfill histórico opcional por lotes empezando por lo reciente (todo el
corpus ≈ $300 — no vale la pena de entrada).

Las columnas destino (`impacto`, `resumen_ia`, `entidades`) existen desde la
migración 0001 y la API ya las expone: `resumen_ia` ya se está poblando;
`impacto` / `entidades` siguen vacías. No hay migración.

## 6. Más fuentes (backlog)

✅ Hecho en la expansión multi-fuente (ver §0): BORA 1ª y 2ª, BCRA
Comunicaciones, bicameral DNU, movimientos HCDN, consultas públicas.

Queda en backlog:
- Senado: re-evaluar si publican export estructurado de proyectos/sanciones
  (los actuales son administrativos); alternativa: scrape HTML de listados.
- BORA 3ª sección (contrataciones) — otro módulo estilo Radar societario.
- CNV, ENACOM, ARCA biblioteca propia (hoy cubiertos parcialmente vía BORA).
- SAIJ / normativa provincial (datos.jus.gob.ar) — radar provincial.
- Alertas sobre avisos societarios (matcher propio sobre aviso_societario).

## 7. Cumplimiento Ley 25.326 (datos personales) — ✅ código / ⏳ trámite

Disparado por una observación pública (Twitter) de que la plataforma "no cumple
la ley de datos personales". Auditoría + cierre de gaps (2026-06-15):

**Hecho en código** (responsable: **Fundación Colossus Lab**,
contacto `devops@colossuslab.org`):
- `/legal` reescrita: sección Responsable de la base, declaración completa de
  datos (incluye IP/user-agent/`last_seen`/`audit_log`), transferencia
  internacional (art. 12, servidores en EE.UU.: AWS/Vercel/Google/Resend +
  Anthropic si IA on), plazos ARCO (acceso 10 días corridos, rect./supr. 5 días
  hábiles) + gratuidad cada 6 meses, y la **leyenda obligatoria de la AAIP**
  (Disp. DNPDP 10/2008).
- Consentimiento **expreso**: checkbox opt-in en `/auth/signin` y `/auth/invite`.
- Derechos self-service: `GET /account/export` (acceso/portabilidad) y
  `DELETE /account` (supresión, con transferencia de ownership en workspaces
  compartidos) — router `apps/api/.../routers/account.py`; UI en
  Configuración → "Tu cuenta y tus datos".
- Retención: task Celery `vigia_workers.maintenance.purge_audit_log` (beat
  semanal, dom 05:00 ART) que borra `audit_log` > `VIGIA_AUDIT_RETENTION_DAYS`
  (default 365). Cookies: NO se agregó banner (solo cookie de sesión necesaria).

**Pendiente (trámite administrativo, NO código):**
1. **Inscribir la base en el Registro Nacional de Bases de Datos** de la AAIP
   (art. 21), a nombre de Fundación Colossus Lab — trámite TAD. Al obtener el
   N° de registro, agregarlo a la sección Responsable de `/legal`.
2. Validación final del texto por abogado de protección de datos.
3. Revisar DPA/condiciones de cada sub-encargado (Google, Resend, AWS, Vercel,
   Anthropic) y guardar evidencia del encuadre de transferencia internacional.
