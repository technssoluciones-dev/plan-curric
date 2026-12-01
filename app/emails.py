# -*- coding: utf-8 -*-
"""
PlanCurric - Envío de correos y revisión de la casilla UTP.

- enviar(): envía por SMTP si hay configuración; si no, guarda el correo como
  archivo .eml en data/outbox (modo sin configurar).
- revisar_bandeja(): se conecta por IMAP a la casilla donde los profesores
  envían sus planificaciones, descarga los adjuntos .docx/.pdf y devuelve los
  archivos para importarlos al sistema.
"""
import email
import email.header
import email.utils
import html
import imaplib
import json
import smtplib
import ssl
import time
import urllib.error
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from db import OUTBOX_DIR

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

DEFAULT_CONFIG = {
    "colegio": "Colegio",
    "puerto": 8765,
    "utp_nombre": "Jefa/jefe UTP",
    "utp_email": "",
    "smtp": {"host": "", "port": 587, "usuario": "", "password": "", "from": "", "tls": True},
    "imap": {"host": "", "port": 993, "usuario": "", "password": "", "carpeta": "INBOX", "ssl": True},
    "api_email": {"proveedor": "", "api_key": "", "remitente": "", "nombre": "PlanCurric"},
    "asunto_aprobacion": "PlanCurric: tu planificación fue aprobada",
    "asunto_observaciones": "PlanCurric: ajustes en tu planificación",
    "firma": "Equipo Técnico Pedagógico (UTP)",
}

_DOMINIOS_WEBMAIL = {
    "gmail.com", "googlemail.com", "hotmail.com", "outlook.com", "live.com", "yahoo.com", "yahoo.es"
}

# Nombres genéricos que, junto a una cuenta webmail, parecen suplantación de
# institución y empujan el correo a la carpeta de spam.
_NOMBRES_GENERICOS = {
    "", "jefa/jefe utp", "jefe/jefe utp", "jefa utp", "jefe utp",
    "coordinación utp", "coordinacion utp", "equipo utp",
}


def _dominio(addr):
    addr = (addr or "").strip().lower()
    return addr.split("@", 1)[1] if "@" in addr else ""


def _es_webmail(addr):
    return _dominio(addr) in _DOMINIOS_WEBMAIL


def _nombre_remitente(cfg, sender_name):
    """Nombre visible del remitente, seguro para filtros anti-spam.

    Un nombre institucional ("Coordinación UTP") sobre una cuenta Gmail/Outlook
    personal se interpreta como suplantación. En ese caso se usa un nombre de
    producto o del colegio, no un cargo.
    """
    nombre = _limpiar_linea(sender_name or cfg.get("utp_nombre") or "")
    if nombre and nombre.lower() not in _NOMBRES_GENERICOS:
        return nombre
    colegio = _limpiar_linea(cfg.get("colegio") or "")
    if colegio and colegio.lower() != "colegio":
        return f"PlanCurric — {colegio}"
    return "PlanCurric"


def _avisos_entrega(smtp, remitente):
    """Advertencias de entregabilidad que se muestran junto al resultado del envío."""
    avisos = []
    usuario = _limpiar_linea(smtp.get("usuario") or "")
    if usuario and _dominio(usuario) and _dominio(remitente) and _dominio(usuario) != _dominio(remitente):
        avisos.append(
            "el remitente (From) no pertenece al mismo dominio que la cuenta SMTP; "
            "usa el mismo correo en Usuario y Remitente para no caer en spam."
        )
    if _es_webmail(remitente):
        avisos.append(
            "envías desde una cuenta webmail personal (Gmail/Outlook); "
            "para máxima entregabilidad usa una casilla del dominio del colegio con "
            "SPF, DKIM y DMARC, o una API con dominio verificado (Brevo/Resend)."
        )
    return avisos


def _es_reply_to_seguro(remitente, reply_addr):
    """Evita Reply-To cruzado entre cuentas webmail gratuitas distintas (señal de spam en Gmail)."""
    if not reply_addr or not es_email_valido(reply_addr):
        return False
    rem = remitente.strip().lower()
    rep = reply_addr.strip().lower()
    if rem == rep:
        return True
    dom_rem = rem.split("@", 1)[1] if "@" in rem else ""
    dom_rep = rep.split("@", 1)[1] if "@" in rep else ""
    if dom_rem in _DOMINIOS_WEBMAIL and dom_rep in _DOMINIOS_WEBMAIL:
        return False
    return True


def _texto_a_html(cuerpo):
    """Convierte el cuerpo plano en HTML simple y limpio para multipart/alternative."""
    bloques = []
    for parrafo in (cuerpo or "").strip().split("\n\n"):
        lineas = "<br>".join(html.escape(linea) for linea in parrafo.split("\n"))
        if lineas:
            bloques.append(f'<p style="margin:0 0 12px 0">{lineas}</p>')
    contenido = "\n".join(bloques) or "<p></p>"
    return (
        '<!DOCTYPE html><html lang="es"><body style="margin:0;padding:16px;'
        'font-family:Segoe UI,Arial,sans-serif;font-size:14px;line-height:1.55;color:#1e293b;">'
        f'<div style="max-width:640px">{contenido}</div></body></html>'
    )


def es_email_valido(valor):
    """Valida formato básico de correo electrónico en una sola línea."""
    s = (valor or "").strip()
    if not s or "\r" in s or "\n" in s or " " in s or s.count("@") != 1:
        return False
    local, dominio = s.split("@", 1)
    return bool(local) and "." in dominio and not dominio.startswith(".") and not dominio.endswith(".")


def cargar_config():
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_CONFIG.items()}
    if CONFIG_PATH.exists():
        try:
            guardada = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            for k, v in guardada.items():
                if k in ("smtp", "imap") and isinstance(v, dict):
                    cfg[k].update({kk: vv for kk, vv in v.items() if vv != "" or kk in ("host", "port")})
                elif k == "api_email" and isinstance(v, dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception:
            pass
    return cfg


def guardar_config(cfg):
    actual = cargar_config()
    actual.update({k: v for k, v in cfg.items() if k not in ("smtp", "imap", "api_email")})
    for clave in ("smtp", "imap", "api_email"):
        if isinstance(cfg.get(clave), dict):
            actual[clave].update(cfg[clave])
    CONFIG_PATH.write_text(json.dumps(actual, ensure_ascii=False, indent=2), encoding="utf-8")
    return actual


def _smtp_configurada():
    cfg = cargar_config()["smtp"]
    return bool(cfg.get("host"))


def _api_configurada(cfg):
    api = cfg.get("api_email") or {}
    return bool(api.get("api_key") and api.get("remitente")
                and (api.get("proveedor") or "").lower() in ("brevo", "resend"))


def _limpiar_linea(valor):
    return (valor or "").replace("\r", " ").replace("\n", " ").strip()


def _enviar_api(api, destino, asunto, cuerpo, reply_to=None, destino_nombre=None):
    proveedor = (api.get("proveedor") or "").lower()
    clave = api.get("api_key", "")
    remitente = api.get("remitente", "")
    nombre = api.get("nombre") or "PlanCurric"
    destinatario = {"email": destino}
    if destino_nombre:
        destinatario["name"] = destino_nombre
    if proveedor == "brevo":
        url = "https://api.brevo.com/v3/smtp/email"
        payload = {
            "sender": {"name": nombre, "email": remitente},
            "to": [destinatario],
            "subject": asunto,
            "textContent": cuerpo,
            "htmlContent": _texto_a_html(cuerpo),
        }
        if reply_to:
            payload["replyTo"] = {"email": reply_to}
        headers = {"api-key": clave}
    elif proveedor == "resend":
        url = "https://api.resend.com/emails"
        payload = {
            "from": f"{nombre} <{remitente}>",
            "to": [f"{destino_nombre} <{destino}>" if destino_nombre else destino],
            "subject": asunto,
            "text": cuerpo,
            "html": _texto_a_html(cuerpo),
        }
        if reply_to:
            payload["reply_to"] = reply_to
        headers = {"Authorization": f"Bearer {clave}"}
    else:
        return "error", "Proveedor de API de correo inválido"

    headers.update({"Content-Type": "application/json", "Accept": "application/json"})
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
        return "enviada", f"Enviado por API {proveedor.title()} a {destino}"
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode("utf-8", "replace")[:300]
        return "error", f"{proveedor.title()} rechazó el envío ({exc.code}): {detalle}"
    except Exception as exc:
        return "error", f"API {proveedor.title()} falló: {exc}"


# Dominios de ejemplo: un correo a estas direcciones rebota y el aviso de rebote
# llega a la casilla remitente. Se pueden cambiar con "dominios_bloqueados" en config.json.
_DOMINIOS_FICTICIOS = {
    "colegio.cl", "example.com", "example.org", "example.net",
    "test.com", "plancurric.local", "localhost",
}
_SUFIJOS_FICTICIOS = (".local", ".invalid", ".test", ".example", ".localhost")


def es_destino_ficticio(addr, cfg=None):
    """True si la dirección es de ejemplo/placeholder y no debe recibir correos reales."""
    dom = _dominio(addr)
    if not dom:
        return True
    bloqueados = set(_DOMINIOS_FICTICIOS)
    if cfg and isinstance(cfg.get("dominios_bloqueados"), list):
        bloqueados = {str(d).strip().lower() for d in cfg["dominios_bloqueados"] if str(d).strip()}
    return dom in bloqueados or dom.endswith(_SUFIJOS_FICTICIOS)


def enviar(destino, asunto, cuerpo, plan_id=None, reply_to=None, sender_name=None, destino_nombre=None):
    """Envía un correo. Devuelve (estado, detalle): enviada | outbox | error."""
    cfg = cargar_config()
    if es_destino_ficticio(destino, cfg):
        return "omitido", (
            f"No se envió: {destino} es una dirección de ejemplo y rebotaría. "
            "Corrige el correo del docente en Profesores."
        )
    remitente = _limpiar_linea(cfg["smtp"].get("from") or cfg["smtp"].get("usuario") or "plancurric@colegio.cl")
    nombre_remitente = _nombre_remitente(cfg, sender_name)

    reply_candidato = _limpiar_linea(reply_to if reply_to is not None else cfg.get("utp_email") or "")
    reply_addr = reply_candidato if _es_reply_to_seguro(remitente, reply_candidato) else ""
    dominio = remitente.split("@", 1)[1] if "@" in remitente else "plancurric.local"

    msg = MIMEMultipart("alternative")
    msg["From"] = email.utils.formataddr((nombre_remitente, remitente))
    msg["To"] = (email.utils.formataddr((_limpiar_linea(destino_nombre), destino))
                 if destino_nombre else _limpiar_linea(destino))
    if reply_addr:
        msg["Reply-To"] = reply_addr
    msg["Subject"] = _limpiar_linea(asunto)
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=dominio)
    msg["Content-Language"] = "es-CL"
    msg["X-Auto-Response-Suppress"] = "All"
    if plan_id:
        msg["X-PlanCurric-Plan"] = str(plan_id)
    msg.attach(MIMEText(cuerpo, "plain", "utf-8"))
    msg.attach(MIMEText(_texto_a_html(cuerpo), "html", "utf-8"))

    api_error = None
    if _api_configurada(cfg):
        estado, detalle = _enviar_api(cfg["api_email"], destino, asunto, cuerpo, reply_to=reply_addr,
                                      destino_nombre=destino_nombre)
        if estado == "enviada":
            return estado, detalle
        api_error = detalle

    smtp = cfg["smtp"]
    if smtp.get("host"):
        try:
            if smtp.get("tls", True):
                server = smtplib.SMTP(smtp["host"], int(smtp.get("port", 587)), timeout=20)
                try:
                    server.starttls(context=ssl.create_default_context())
                except smtplib.SMTPNotSupportedError:
                    pass
            else:
                server = smtplib.SMTP_SSL(smtp["host"], int(smtp.get("port", 465)), timeout=20)
            if smtp.get("usuario"):
                server.login(smtp["usuario"], smtp.get("password", ""))
            server.send_message(msg, from_addr=remitente, to_addrs=[destino])
            server.quit()
            detalle = f"Enviado por SMTP a {destino}"
            avisos = _avisos_entrega(smtp, remitente)
            if avisos:
                detalle += " · Aviso: " + " ".join(avisos)
            return "enviada", detalle
        except Exception as exc:
            return "error", f"SMTP falló ({exc}); se guarda en bandeja de salida"
    # sin SMTP: guardar .eml
    safe = "".join(c for c in destino if c.isalnum() or c in "@._-")
    path = OUTBOX_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}_{safe or 'destino'}.eml"
    path.write_bytes(msg.as_bytes())
    if api_error:
        return "error", f"{api_error}; se guarda en bandeja de salida"
    return "outbox", f"Guardado en data/outbox ({path.name}) — configura SMTP o una API de correo para envío automático"


def _decodificar(part):
    raw = part.get_payload(decode=True)
    charset = part.get_content_charset() or "utf-8"
    try:
        return raw.decode(charset, "replace")
    except Exception:
        return raw.decode("latin-1", "replace")


def revisar_bandeja(max_correos=25, solo_no_leidos=True):
    """
    Revisa la casilla IMAP y devuelve [{remitente, asunto, fecha, adjuntos:[{nombre, contenido}]}].
    No marca los correos como leídos: la jefa UTP mantiene su flujo normal de correo.
    """
    cfg = cargar_config()["imap"]
    if not cfg.get("host"):
        raise RuntimeError("No hay casilla IMAP configurada (Configuración → Casilla de correo).")
    if cfg.get("ssl", True):
        conn = imaplib.IMAP4_SSL(cfg["host"], int(cfg.get("port", 993)), ssl_context=ssl.create_default_context())
    else:
        conn = imaplib.IMAP4(cfg["host"], int(cfg.get("port", 143)))
    conn.login(cfg["usuario"], cfg.get("password", ""))
    conn.select(cfg.get("carpeta", "INBOX"), readonly=True)
    criterio = "(UNSEEN)" if solo_no_leidos else "(ALL)"
    tipo, datos = conn.search(None, criterio)
    ids = datos[0].split()[-max_correos:]
    mensajes = []
    try:
        for mid in ids:
            tipo, data = conn.fetch(mid, "(RFC822)")
            if tipo != "OK" or not data or data[0] is None:
                continue
            raw = data[0][1]
            msg = email.message_from_bytes(raw)
            de = email.utils.parseaddr(str(msg.get("From", "")))[1]
            asunto = str(email.header.make_header(email.header.decode_header(msg.get("Subject", ""))))
            fecha = msg.get("Date", "")
            adjuntos = []
            if msg.is_multipart():
                for parte in msg.walk():
                    nombre = parte.get_filename()
                    if nombre:
                        nombre = str(email.header.make_header(email.header.decode_header(nombre)))
                        contenido = parte.get_payload(decode=True)
                        if contenido and nombre.lower().endswith((".docx", ".pdf")):
                            adjuntos.append({"nombre": nombre, "contenido": contenido})
            mensajes.append({"remitente": de, "asunto": asunto, "fecha": fecha, "adjuntos": adjuntos})
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    return mensajes
