/**
 * Relay de email: recibe un mail por HTTPS desde el worker/API (Railway) y lo
 * manda por el SMTP propio del dominio (mail.nuevosbaires.com.ar).
 *
 * Existe porque Railway Hobby bloquea el SMTP saliente (25/465/587/2525) y el
 * servidor de correo solo atiende en 465/587. Vercel sí permite SMTP saliente.
 *
 * Auth: `Authorization: Bearer <EMAIL_RELAY_SECRET>` (mismo valor en Vercel y
 * Railway). Sin secreto configurado la ruta responde 503: nunca queda abierta.
 *
 * Variables (Vercel): EMAIL_RELAY_SECRET, SMTP_HOST, SMTP_PORT, SMTP_USER,
 * SMTP_PASSWORD y opcional EMAIL_FROM (display name; la dirección es SMTP_USER).
 */
import { createHash, timingSafeEqual } from 'node:crypto';
import nodemailer from 'nodemailer';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
export const maxDuration = 60;

const MAX_DESTINATARIOS = 1; // un mail por pedido: el worker ya arma uno por usuario

let transporter;
function getTransporter() {
  if (!transporter) {
    const port = Number(process.env.SMTP_PORT || 587);
    transporter = nodemailer.createTransport({
      host: process.env.SMTP_HOST,
      port,
      secure: port === 465, // 465 = TLS directo; 587 = STARTTLS
      requireTLS: port !== 465,
      auth: { user: process.env.SMTP_USER, pass: process.env.SMTP_PASSWORD },
      connectionTimeout: 20_000,
      greetingTimeout: 20_000,
      socketTimeout: 30_000,
    });
  }
  return transporter;
}

function autorizado(req) {
  const secreto = process.env.EMAIL_RELAY_SECRET || '';
  const header = req.headers.get('authorization') || '';
  const token = header.startsWith('Bearer ') ? header.slice(7) : '';
  // Comparación en tiempo constante sobre hashes (mismo largo siempre).
  const a = createHash('sha256').update(token).digest();
  const b = createHash('sha256').update(secreto).digest();
  return token.length > 0 && timingSafeEqual(a, b);
}

function remitente() {
  const user = process.env.SMTP_USER;
  const from = process.env.EMAIL_FROM || '';
  // Usamos solo el display name de EMAIL_FROM: el servidor exige que la
  // dirección coincida con la cuenta autenticada.
  const nombre = from.includes('<') ? from.slice(0, from.indexOf('<')).trim() : '';
  return nombre ? { name: nombre.replace(/^"|"$/g, ''), address: user } : user;
}

const esEmail = (v) => typeof v === 'string' && /^[^\s@<>,]+@[^\s@<>,]+\.[^\s@<>,]+$/.test(v);

export async function POST(req) {
  const configurado =
    process.env.EMAIL_RELAY_SECRET && process.env.SMTP_HOST && process.env.SMTP_USER && process.env.SMTP_PASSWORD;
  if (!configurado) {
    return Response.json({ error: 'relay_no_configurado' }, { status: 503 });
  }
  if (!autorizado(req)) {
    return Response.json({ error: 'no_autorizado' }, { status: 401 });
  }

  let body;
  try {
    body = await req.json();
  } catch {
    return Response.json({ error: 'json_invalido' }, { status: 400 });
  }
  const { to, subject, html, text, attachments } = body || {};
  const destinatarios = Array.isArray(to) ? to : [to];
  if (
    destinatarios.length === 0 ||
    destinatarios.length > MAX_DESTINATARIOS ||
    !destinatarios.every(esEmail) ||
    typeof subject !== 'string' ||
    !subject ||
    typeof html !== 'string'
  ) {
    return Response.json({ error: 'pedido_invalido' }, { status: 400 });
  }

  const adjuntos = Array.isArray(attachments)
    ? attachments
        .filter((a) => a && typeof a.filename === 'string' && typeof a.content === 'string')
        .map((a) => ({
          filename: a.filename,
          content: Buffer.from(a.content, 'base64'),
          contentType: typeof a.contentType === 'string' ? a.contentType : undefined,
        }))
    : [];

  try {
    const info = await getTransporter().sendMail({
      from: remitente(),
      to: destinatarios,
      subject,
      html,
      text: typeof text === 'string' ? text : undefined,
      attachments: adjuntos,
    });
    return Response.json({ sent: true, id: info.messageId });
  } catch (err) {
    console.error('[email-relay] error SMTP:', err?.code || '', err?.message || err);
    return Response.json({ error: 'smtp_fallo', detalle: String(err?.message || err).slice(0, 300) }, { status: 502 });
  }
}
