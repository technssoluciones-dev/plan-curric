# -*- coding: utf-8 -*-
"""
PlanCurric - Servidor web (stdlib, sin dependencias externas).

API REST con roles UTP/Profesor:
  Autenticación ........ POST /api/login, /api/logout, GET /api/me
  Panel ................ GET  /api/panel
  Usuarios (UTP) ....... GET/POST /api/usuarios, POST /api/usuarios/{id}
  Planificaciones ...... GET/POST /api/planificaciones, GET /api/planificaciones/{id}
  Versión nueva ........ POST /api/planificaciones/{id}/version (profesor reenvía)
  Decisión UTP ......... POST /api/planificaciones/{id}/decidir {accion, mensaje, modo}
  Avance ............... POST /api/planificaciones/{id}/avance {ejecutadas}
  Edición campos ....... POST /api/planificaciones/{id}/editar
  Archivo original ..... GET  /api/planificaciones/{id}/archivo
  Casilla de email ..... POST /api/bandeja  (IMAP: importa adjuntos y notifica)
  Notificaciones ....... GET  /api/notificaciones, POST /api/notificaciones/{id}/reenviar
  Configuración ........ GET/POST /api/config

Los profesores envían su planificación (Word/PDF); el sistema la analiza,
genera recomendaciones y la jefa/jefe UTP toma la decisión final (siempre UTP).
"""
import hashlib
import importlib
import json
import mimetypes
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
import unicodedata
import urllib.parse
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import alertas
import analyzer
import bases_curriculares
import cobertura
import cronograma
import db
import emails
from parser_calendario import parse_calendario
from parser_docx import parsear_archivo
from parser_plan_anual import parse_plan_anual

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_BODY = 40 * 1024 * 1024

COOKIES_OK = {"sesion"}

# Previsualizaciones del plan anual pendientes de confirmación (en memoria).
_PREVIEWS = {}
_PREVIEW_TTL = 30 * 60


# ------------------------------------------------------------------ utilidades http

def parse_multipart(content_type, body):
    """Parser multipart/form-data simple. Devuelve (campos, archivos)."""
    m = re.search(r'boundary="?([^";]+)"?', content_type or "")
    if not m:
        return {}, []
    boundary = ("--" + m.group(1)).encode()
    campos, archivos = {}, []
    for parte in body.split(boundary):
        parte = parte.strip(b"\r\n")
        if not parte or parte == b"--":
            continue
        if b"\r\n\r\n" not in parte:
            continue
        head, _, contenido = parte.partition(b"\r\n\r\n")
        headers = head.decode("utf-8", "replace")
        nm = re.search(r'name="([^"]*)"', headers)
        fn = re.search(r'filename="([^"]*)"', headers)
        if not nm:
            continue
        contenido = contenido.rstrip(b"\r\n")
        if fn and contenido:
            archivos.append({"campo": nm.group(1), "nombre": fn.group(1), "contenido": contenido})
        else:
            campos[nm.group(1)] = contenido.decode("utf-8", "replace")
    return campos, archivos


def tipo_archivo(nombre):
    return "docx" if nombre.lower().endswith(".docx") else ("pdf" if nombre.lower().endswith(".pdf") else None)


def _clave_comparacion(valor):
    """Normaliza metadatos para reconocer la misma unidad sin depender de tildes o espacios."""
    texto = unicodedata.normalize("NFD", str(valor or "").lower())
    return " ".join("".join(c for c in texto if unicodedata.category(c) != "Mn").split())


def _plan_coincide(plan, datos):
    if not _clave_comparacion(datos.get("nombre_unidad")):
        return False
    if _clave_comparacion(plan.get("nombre_unidad")) != _clave_comparacion(datos.get("nombre_unidad")):
        return False
    for campo in ("asignatura", "curso", "docente_nombre"):
        anterior = _clave_comparacion(plan.get(campo))
        nuevo = _clave_comparacion(datos.get(campo))
        # Los metadatos faltantes no impiden reconocer una corrección; dos valores
        # distintos sí impiden fusionar planificaciones por error.
        if anterior and nuevo and anterior != nuevo:
            return False
    return True


def _detectar_plan_existente(usuario, docente_seleccionado, datos):
    """Devuelve las planificaciones activas equivalentes; ninguna o una sola es una coincidencia segura."""
    estados_actualizables = {"enviada", "en_analisis", "observada"}
    if usuario["rol"] == "profesor":
        planes = db.listar_planificaciones(usuario_id=usuario["id"])
    elif docente_seleccionado:
        planes = db.listar_planificaciones(usuario_id=docente_seleccionado)
    else:
        planes = db.listar_planificaciones()
    return [
        p for p in planes
        if p.get("estado") in estados_actualizables and _plan_coincide(p, datos)
    ]


# ------------------------------------------------------------------ hook de rutas (docs/CONTRATOS.md, sección 2)
# Cada módulo expone dos diccionarios GET y POST; la clave es el primer segmento después de /api/.
# Un módulo ausente (otra cuenta aún no lo entrega) no rompe el servidor.

MODULOS_RUTAS = ("rutas_api", "rutas_importacion", "rutas_plantillas", "rutas_dashboard")
_RUTAS = None
_RUTAS_LOCK = threading.Lock()


def _cargar_rutas():
    """Devuelve {"GET": {...}, "POST": {...}} combinando los módulos disponibles (se carga una vez)."""
    global _RUTAS
    with _RUTAS_LOCK:
        if _RUTAS is not None:
            return _RUTAS
        tablas = {"GET": {}, "POST": {}}
        for nombre in MODULOS_RUTAS:
            try:
                modulo = importlib.import_module(nombre)
            except ImportError as exc:
                print(f"[rutas] módulo {nombre} no disponible: {exc}")
                continue
            for metodo in ("GET", "POST"):
                for clave, handler in (getattr(modulo, metodo, None) or {}).items():
                    if clave in tablas[metodo]:
                        print(f"[rutas] {metodo} /api/{clave} ya estaba registrada; se ignora la de {nombre}")
                        continue
                    tablas[metodo][clave] = handler
        _RUTAS = tablas
        return _RUTAS


def _buscar_ruta(metodo, partes):
    if len(partes) < 2:
        return None
    return _cargar_rutas()[metodo].get(partes[1])


class Handler(BaseHTTPRequestHandler):
    server_version = "PlanCurric/1.0"

    # -------------------------------------------------------------- respuestas
    def _json(self, status, obj, cookies=None):
        data = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for c in cookies or []:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status, mensaje):
        self._json(status, {"error": mensaje})

    def _cookie(self, nombre):
        for parte in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = parte.strip().partition("=")
            if k == nombre:
                return v
        return None

    def _leer_cuerpo(self):
        largo = int(self.headers.get("Content-Length") or 0)
        if largo > MAX_BODY:
            raise ValueError("Archivo demasiado grande (máx. 40 MB)")
        return self.rfile.read(largo)

    # -------------------------------------------------------------- autenticación
    def _usuario(self):
        token = self._cookie("sesion")
        if not token:
            auth = self.headers.get("Authorization") or ""
            if auth.startswith("Bearer "):
                token = auth[7:]
        return db.usuario_de_sesion(token)

    def _utp(self):
        u = self._usuario()
        if not u:
            self._error(401, "Sesión no iniciada")
            return None
        if u["rol"] != "utp":
            self._error(403, "Solo el equipo UTP puede realizar esta acción")
            return None
        return u

    def _usuario_api_v1(self):
        """Autentica /api/v1/* solo con token de API (Authorization: Bearer). Devuelve el usuario UTP o None
        (en ese caso ya respondió 401/403)."""
        auth = self.headers.get("Authorization") or ""
        token = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
        u = db.usuario_de_token(token)
        if not u:
            self._error(401, "Token de API inválido, revocado o ausente")
            return None
        if u["rol"] != "utp":
            self._error(403, "El token no pertenece a un usuario UTP")
            return None
        return u

    # -------------------------------------------------------------- GET
    def do_GET(self):
        try:
            ruta = urllib.parse.urlparse(self.path)
            partes = ruta.path.strip("/").split("/")
            query = urllib.parse.parse_qs(ruta.query)

            if ruta.path == "/" or not partes[0]:
                return self._archivo_estatico("index.html")
            if not partes[0].startswith("api"):
                return self._archivo_estatico(ruta.path.lstrip("/"))

            if partes[1] == "login-ping":
                return self._json(200, {"ok": True})

            # API de integración: token de API en vez de sesión (se resuelve antes de exigir sesión).
            if partes[1] == "v1":
                usuario = self._usuario_api_v1()
                if not usuario:
                    return
                handler = _buscar_ruta("GET", partes)
                if not handler:
                    return self._error(404, "Ruta no encontrada")
                return handler(self, usuario, partes, query)

            usuario = self._usuario()
            if not usuario:
                return self._error(401, "Sesión no iniciada")

            handler = _buscar_ruta("GET", partes)
            if handler:
                return handler(self, usuario, partes, query)

            if partes[1] == "me":
                u = dict(usuario)
                u.pop("password_hash", None)
                u.pop("password_salt", None)
                return self._json(200, {"usuario": u})

            if partes[1] == "cronograma":
                usuario_id = None if usuario["rol"] == "utp" else usuario["id"]
                planes = db.listar_planificaciones(usuario_id=usuario_id)
                calendarios = db.listar_evaluaciones_calendario(usuario_id=usuario_id)
                items = cronograma.listar_evaluaciones(planes)
                items += cronograma.listar_evaluaciones_calendario(calendarios)
                items.sort(key=lambda item: (
                    not bool(item["fecha"]), item["fecha"],
                    item.get("plan_id") or 0, item.get("calendario_id") or 0, item["evaluacion_id"]
                ))
                for filtro, campo in (("curso", "curso"), ("asignatura", "asignatura"), ("docente", "docente")):
                    valor = (query.get(filtro, [""])[0] or "").strip().casefold()
                    if valor:
                        items = [item for item in items if str(item[campo]).casefold() == valor]
                return self._json(200, {
                    "evaluaciones": items,
                    "hoy": date.today().isoformat(),
                    "cursos": sorted({item["curso"] for item in items if item["curso"]}),
                    "asignaturas": sorted({item["asignatura"] for item in items if item["asignatura"]}),
                    "docentes": sorted({item["docente"] for item in items if item["docente"]}),
                })

            if partes[1] == "panel":
                if usuario["rol"] == "utp":
                    stats = db.stats_panel()
                    recientes = db.listar_planificaciones()[:6]
                    resultado_alertas = alertas.verificar_alertas()
                    return self._json(200, {
                        "stats": stats,
                        "recientes": recientes,
                        "alertas": resultado_alertas,
                    })
                propias = db.listar_planificaciones(usuario_id=usuario["id"])
                en_curso = [p for p in propias if p["estado"] in ("aprobada", "en_ejecucion")]
                stats = {
                    "mias": len(propias),
                    "observadas": len([p for p in propias if p["estado"] == "observada"]),
                    "aprobadas": len([p for p in propias if p["estado"] in ("aprobada", "en_ejecucion", "cerrada")]),
                    "avance_promedio": round(sum(p["porcentaje_avance"] for p in en_curso) / len(en_curso), 1) if en_curso else 0.0,
                }
                return self._json(200, {"stats": stats, "recientes": propias[:6]})

            if partes[1] == "planificaciones":
                if len(partes) == 2:
                    if usuario["rol"] == "utp":
                        planes = db.listar_planificaciones(
                            estado=query.get("estado", [None])[0],
                            asignatura=query.get("asignatura", [None])[0])
                    else:
                        planes = db.listar_planificaciones(usuario_id=usuario["id"],
                                                           estado=query.get("estado", [None])[0])
                    return self._json(200, {"planificaciones": planes})
                if len(partes) == 4 and partes[3] == "archivo":
                    plan = db.obtener_plan(int(partes[2]))
                    if not plan or (usuario["rol"] != "utp" and plan["usuario_id"] != usuario["id"]):
                        return self._error(404, "Archivo no disponible")
                    path = Path(plan["archivo_ruta"])
                    if not path.is_file():
                        return self._error(404, "Archivo no encontrado")
                    data = path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition",
                                     f"attachment; filename*=UTF-8''{urllib.parse.quote(plan['archivo_nombre'])}")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                plan = db.obtener_plan(int(partes[2]))
                if not plan:
                    return self._error(404, "Planificación no encontrada")
                if usuario["rol"] != "utp" and plan["usuario_id"] != usuario["id"]:
                    return self._error(403, "No puedes ver esta planificación")
                plan["profesor_sistema"] = (db.buscar_usuario_por_id(plan["usuario_id"]) or {}).get("nombre", "")
                plan["profesor_email"] = (db.buscar_usuario_por_id(plan["usuario_id"]) or {}).get("email", "")
                plan["historial"] = db.historial_versiones(plan["id"])
                plan["revisiones"] = db.obtener_revisiones(plan["id"])
                if plan.get("analisis"):
                    plan["mensaje_sugerido"] = analyzer.texto_retroalimentacion(plan["analisis"], plan)
                    plan["bloques_sugeridos"] = "\n".join(analyzer.lineas_bloques(
                        analyzer.bloques_retroalimentacion(plan["analisis"], plan)))
                anual = cobertura.buscar_plan_anual(
                    db.listar_planes_anuales(), plan.get("asignatura"), plan.get("curso"))
                plan["cobertura"] = (cobertura.comparar_unidad(plan, anual) if anual else {
                    "disponible": False,
                    "estado": "sin_plan_anual",
                    "motivo": "No hay un plan anual cargado para esta asignatura y curso.",
                    "bloques": [],
                })
                return self._json(200, {"planificacion": plan})

            if partes[1] == "planes-anuales":
                if len(partes) == 2:
                    return self._json(200, {
                        "planes": db.listar_planes_anuales(),
                        "bases": bases_curriculares.version(),
                    })
                if len(partes) == 4 and partes[3] == "archivo":
                    plan = db.obtener_plan_anual(int(partes[2]))
                    if not plan:
                        return self._error(404, "Plan anual no encontrado")
                    path = Path(plan["archivo_ruta"])
                    if not path.is_file():
                        return self._error(404, "Archivo no encontrado")
                    data = path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition",
                                     f"attachment; filename*=UTF-8''{urllib.parse.quote(plan['archivo_nombre'])}")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                plan = db.obtener_plan_anual(int(partes[2]))
                if not plan:
                    return self._error(404, "Plan anual no encontrado")
                plan["evaluacion"] = cobertura.evaluar_plan_anual(plan.get("datos"))
                plan["cobertura_unidades"] = (self._cobertura_por_unidad(plan)
                                              if usuario["rol"] == "utp" else [])
                return self._json(200, {"plan_anual": plan})

            if partes[1] == "bases-curriculares":
                return self._json(200, {
                    "version": bases_curriculares.version(),
                    "catalogo": bases_curriculares.resumen_catalogo(),
                })

            if partes[1] == "usuarios":
                if not self._utp():
                    return
                return self._json(200, {"usuarios": db.listar_usuarios(solo_activos=False)})

            if partes[1] == "notificaciones":
                if usuario["rol"] != "utp":
                    email_propio = (usuario.get("email") or "").strip().lower()
                    propias = [n for n in db.listar_notificaciones(500)
                               if (n.get("destino") or "").strip().lower() == email_propio]
                    return self._json(200, {"notificaciones": propias})
                return self._json(200, {"notificaciones": db.listar_notificaciones(200)})

            if partes[1] == "config":
                if not self._utp():
                    return
                cfg = emails.cargar_config()
                if not cfg.get("utp_email"):
                    cfg["utp_email"] = usuario.get("email") or ""
                if not cfg.get("utp_nombre"):
                    cfg["utp_nombre"] = usuario.get("nombre") or "Jefa/jefe UTP"
                cfg["smtp"] = {**cfg["smtp"], "password": "•••" if cfg["smtp"].get("password") else ""}
                cfg["imap"] = {**cfg["imap"], "password": "•••" if cfg["imap"].get("password") else ""}
                cfg["api_email"] = {**cfg["api_email"],
                                    "api_key": "•••" if cfg["api_email"].get("api_key") else ""}
                return self._json(200, {"config": cfg})

            return self._error(404, "Ruta no encontrada")
        except BrokenPipeError:
            pass
        except Exception:
            traceback.print_exc()
            try:
                self._error(500, "Error interno del servidor")
            except Exception:
                pass

    # -------------------------------------------------------------- POST
    def do_POST(self):
        try:
            ruta = urllib.parse.urlparse(self.path)
            partes = ruta.path.strip("/").split("/")

            if partes[0] == "api" and partes[1] == "login":
                cuerpo = json.loads(self._leer_cuerpo().decode("utf-8") or "{}")
                u = db.autenticar(cuerpo.get("usuario", ""), cuerpo.get("password", ""))
                if not u:
                    return self._error(401, "Usuario o contraseña incorrectos")
                token = db.crear_sesion(u["id"])
                cookie = f"sesion={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=1209600"
                return self._json(200, {"ok": True, "rol": u["rol"], "nombre": u["nombre"]}, [cookie])

            if partes[0] == "api" and partes[1] == "logout":
                token = self._cookie("sesion")
                if token:
                    db.cerrar_sesion(token)
                return self._json(200, {"ok": True}, ["sesion=; Path=/; Max-Age=0"])

            if len(partes) > 1 and partes[0] == "api" and partes[1] == "v1":
                return self._error(405, "La API de integración /api/v1 es de solo lectura")

            usuario = self._usuario()
            if not usuario:
                return self._error(401, "Sesión no iniciada")

            handler = _buscar_ruta("POST", partes)
            if handler:
                return handler(self, usuario, partes, urllib.parse.parse_qs(ruta.query))

            if partes[1] == "calendarios" and len(partes) == 2:
                return self._subir_calendario(usuario)

            if partes[1] == "calendarios" and len(partes) == 4 and partes[3] == "evaluacion":
                calendario = db.obtener_calendario(int(partes[2]))
                if not calendario:
                    return self._error(404, "Calendario no encontrado")
                if usuario["rol"] != "utp" and calendario["usuario_id"] != usuario["id"]:
                    return self._error(403, "No puedes modificar este calendario")
                cuerpo = json.loads(self._leer_cuerpo().decode("utf-8") or "{}")
                return self._editar_evaluacion_calendario(usuario, calendario, cuerpo)

            if partes[1] == "planes-anuales" and len(partes) == 3 and partes[2] == "previsualizar":
                return self._previsualizar_plan_anual(usuario)
            if partes[1] == "planes-anuales" and len(partes) == 2:
                return self._guardar_plan_anual(usuario)
            if partes[1] == "planes-anuales" and len(partes) == 4 and partes[3] == "eliminar":
                return self._eliminar_plan_anual(usuario, int(partes[2]))

            if partes[1] == "planificaciones" and len(partes) == 2:
                return self._subir_planificacion(usuario)

            if partes[1] == "planificaciones" and len(partes) == 4:
                pid = int(partes[2])
                plan = db.obtener_plan(pid)
                if not plan:
                    return self._error(404, "Planificación no encontrada")
                accion = partes[3]

                if accion in ("decidir", "cerrar", "editar", "analizar", "revision", "eliminar"):
                    if usuario["rol"] != "utp":
                        return self._error(403, "Solo el equipo UTP puede realizar esta acción")
                elif accion in ("version", "avance", "evaluacion"):
                    if usuario["rol"] != "utp" and plan["usuario_id"] != usuario["id"]:
                        return self._error(403, "No puedes modificar esta planificación")
                else:
                    return self._error(404, "Acción no encontrada")

                # version usa multipart; las demás JSON
                if accion == "version":
                    if plan["estado"] not in ("enviada", "en_analisis", "observada"):
                        return self._error(409, "Esta planificación ya fue aprobada o cerrada; "
                                                "no admite nuevas versiones.")
                    return self._subir_planificacion(usuario, plan_previo=plan)

                cuerpo = json.loads(self._leer_cuerpo().decode("utf-8") or "{}")

                if accion == "decidir":
                    return self._decidir(usuario, plan, cuerpo)
                if accion == "cerrar":
                    db.actualizar_plan(pid, estado="cerrada")
                    db.nueva_version(pid, "cerrada", "Unidad finalizada", usuario["nombre"])
                    return self._json(200, {"ok": True, "estado": "cerrada"})
                if accion == "analizar":
                    return self._reanalizar(plan, usuario)
                if accion == "editar":
                    return self._editar(usuario, plan, cuerpo)
                if accion == "evaluacion":
                    return self._editar_evaluacion(usuario, plan, cuerpo)
                if accion == "eliminar":
                    db.eliminar_plan(pid)
                    # Solo se borra el archivo administrado por PlanCurric, nunca una ruta externa.
                    try:
                        archivo = Path(plan["archivo_ruta"]).resolve()
                        archivo.relative_to(db.ARCHIVOS_DIR.resolve())
                        archivo.unlink(missing_ok=True)
                    except (OSError, ValueError):
                        pass
                    return self._json(200, {"ok": True, "id": pid})
                if accion == "avance":
                    return self._avance(usuario, plan, cuerpo)
                if accion == "revision":
                    return self._revision(usuario, plan, cuerpo)

            if partes[1] == "usuarios":
                if not self._utp():
                    return
                cuerpo = json.loads(self._leer_cuerpo().decode("utf-8") or "{}")
                if len(partes) == 2:
                    rol = (cuerpo.get("rol") or "").strip()
                    nombre = (cuerpo.get("nombre") or "").strip()
                    email_u = (cuerpo.get("email") or "").strip().lower()
                    password = cuerpo.get("password") or ""
                    if rol not in ("utp", "profesor"):
                        return self._error(400, "Rol inválido")
                    if not nombre or not email_u:
                        return self._error(400, "Faltan datos (nombre y email son obligatorios)")
                    if not emails.es_email_valido(email_u):
                        return self._error(400, "El email ingresado no es válido")
                    if rol == "utp" and not password:
                        return self._error(400, "Faltan datos (contraseña obligatoria para UTP)")
                    if not password:
                        # Docente registrado sin acceso propio: clave aleatoria no predecible.
                        password = secrets.token_urlsafe(24)
                    uid = db.crear_usuario(
                        nombre, email_u, rol, password,
                        asignaturas=(cuerpo.get("asignaturas") or "").strip())
                    if not uid:
                        return self._error(409, "Ya existe un usuario con ese email")
                    return self._json(200, {"ok": True, "id": uid})
                uid = int(partes[2])
                if cuerpo.get("email"):
                    email_u = cuerpo["email"].strip().lower()
                    if not emails.es_email_valido(email_u):
                        return self._error(400, "El email ingresado no es válido")
                    cuerpo["email"] = email_u
                if cuerpo.get("password"):
                    db.cambiar_password(uid, cuerpo["password"])
                campos = {k: v for k, v in cuerpo.items()
                          if k in ("nombre", "email", "rol", "asignaturas", "activo") and k != "password"}
                try:
                    db.actualizar_usuario(uid, **campos)
                except sqlite3.IntegrityError:
                    return self._error(409, "Ya existe un usuario con ese email")
                return self._json(200, {"ok": True})

            if partes[1] == "bandeja":
                if not self._utp():
                    return
                return self._revisar_bandeja(usuario)

            if (partes[1] == "notificaciones" and partes[2:3] and partes[2].isdigit()
                    and (len(partes) == 3 or (len(partes) == 4 and partes[3] == "reenviar"))):
                if not self._utp():
                    return
                nid = int(partes[2])
                conn_list = [n for n in db.listar_notificaciones(500) if n["id"] == nid]
                if not conn_list:
                    return self._error(404, "Notificación no encontrada")
                n = conn_list[0]
                estado, detalle = emails.enviar(n["destino"], n["asunto"], n["cuerpo"], n["plan_id"])
                db.marcar_notificacion(nid, estado, detalle)
                return self._json(200, {"ok": True, "estado": estado, "detalle": detalle})

            if partes[1] == "config" and len(partes) == 3 and partes[2] == "probar-email":
                if not self._utp():
                    return
                cuerpo = json.loads(self._leer_cuerpo().decode("utf-8") or "{}")
                destino = (cuerpo.get("destino") or cuerpo.get("docente_email") or "").strip()
                if not destino:
                    return self._error(400, "Indica el correo de destino")
                if not emails.es_email_valido(destino):
                    return self._error(400, "El correo de destino no es válido")
                docente_nombre = (cuerpo.get("docente_nombre") or "").replace("\r", " ").replace("\n", " ").strip()
                asunto_custom = (cuerpo.get("asunto") or "").replace("\r", " ").replace("\n", " ").strip()
                mensaje_custom = (cuerpo.get("mensaje") or "").strip()

                cfg = emails.cargar_config()
                utp_nombre = (cfg.get("utp_nombre") or usuario.get("nombre") or "Jefa/jefe UTP").strip()
                utp_email = (cfg.get("utp_email") or usuario.get("email") or "").strip()
                firma = (cfg.get("firma") or "Equipo Técnico Pedagógico (UTP)").strip()
                colegio = (cfg.get("colegio") or "Colegio").strip()

                saludo = f"Estimado/a {docente_nombre}," if docente_nombre else "Estimado/a docente,"
                pie_utp = f"{utp_nombre} ({utp_email})" if utp_email else utp_nombre
                if mensaje_custom:
                    asunto = asunto_custom or f"PlanCurric ({colegio}): mensaje de Jefatura UTP"
                    texto = f"{saludo}\n\n{mensaje_custom}\n\nAtentamente,\n{pie_utp}\n{firma}"
                else:
                    asunto = asunto_custom or "PlanCurric: correo de prueba"
                    texto = (
                        f"{saludo}\n\n"
                        f"Este es un correo de prueba enviado por {pie_utp} desde PlanCurric.\n\n"
                        "Si lo recibiste, el envío automático de correos está funcionando correctamente.\n\n"
                        f"{firma}"
                    )

                estado, detalle = emails.enviar(
                    destino, asunto, texto, None, reply_to=utp_email, sender_name=utp_nombre,
                    destino_nombre=docente_nombre,
                )
                nid = db.registrar_notificacion(None, destino, asunto, texto)
                db.marcar_notificacion(nid, estado, detalle)
                return self._json(200, {
                    "ok": estado == "enviada",
                    "estado": estado,
                    "detalle": detalle,
                    "destino": destino,
                    "docente_nombre": docente_nombre,
                })

            if partes[1] == "config":
                if not self._utp():
                    return
                cuerpo = json.loads(self._leer_cuerpo().decode("utf-8") or "{}")
                if "utp_nombre" in cuerpo:
                    cuerpo["utp_nombre"] = (cuerpo.get("utp_nombre") or "").replace("\r", " ").replace("\n", " ").strip()
                if "utp_email" in cuerpo:
                    utp_email = (cuerpo.get("utp_email") or "").strip().lower()
                    if utp_email and not emails.es_email_valido(utp_email):
                        return self._error(400, "El email del Jefe/a de UTP no es válido")
                    if utp_email:
                        otro = db.buscar_usuario_por_email(utp_email)
                        if otro and otro["id"] != usuario["id"]:
                            return self._error(409, "Ese correo ya pertenece a otro usuario registrado")
                    cuerpo["utp_email"] = utp_email
                for clave in ("smtp", "imap"):
                    if isinstance(cuerpo.get(clave), dict) and cuerpo[clave].get("password") == "•••":
                        cuerpo[clave].pop("password")
                if isinstance(cuerpo.get("api_email"), dict) and cuerpo["api_email"].get("api_key") == "•••":
                    cuerpo["api_email"].pop("api_key")
                cfg = emails.guardar_config(cuerpo)

                cambios_utp = {}
                if cfg.get("utp_nombre"):
                    cambios_utp["nombre"] = cfg["utp_nombre"]
                if cfg.get("utp_email"):
                    cambios_utp["email"] = cfg["utp_email"].lower()
                if cambios_utp:
                    db.actualizar_usuario(usuario["id"], **cambios_utp)

                return self._json(200, {"ok": True, "config": {
                    **cfg,
                    "smtp": {**cfg["smtp"], "password": "•••" if cfg["smtp"].get("password") else ""},
                    "imap": {**cfg["imap"], "password": "•••" if cfg["imap"].get("password") else ""},
                    "api_email": {**cfg["api_email"],
                                  "api_key": "•••" if cfg["api_email"].get("api_key") else ""},
                }, "utp_usuario": {
                    "nombre": cfg.get("utp_nombre") or usuario.get("nombre") or "",
                    "email": cfg.get("utp_email") or usuario.get("email") or "",
                }})

            return self._error(404, "Ruta no encontrada")
        except BrokenPipeError:
            pass
        except json.JSONDecodeError:
            self._error(400, "Cuerpo JSON inválido")
        except Exception:
            traceback.print_exc()
            try:
                self._error(500, "Error interno del servidor")
            except Exception:
                pass

    # -------------------------------------------------------------- lógica planificaciones
    # -------------------------------------------------------------- plan anual

    def _cobertura_por_unidad(self, plan_anual):
        """Unidades del colegio comparadas contra este plan anual."""
        salida = []
        for plan in db.listar_planificaciones():
            curso_ref = plan.get("curso") or plan.get("asignatura")
            if not cobertura.buscar_plan_anual([plan_anual], plan.get("asignatura"), curso_ref):
                continue
            resultado = cobertura.comparar_unidad(plan, plan_anual)
            if not resultado.get("disponible"):
                continue
            salida.append({
                "plan_id": plan["id"],
                "unidad": plan.get("nombre_unidad") or f"Planificación {plan['id']}",
                "curso": plan.get("curso") or "",
                "docente": plan.get("docente_nombre") or plan.get("profesor_sistema") or "",
                "estado": resultado["estado"],
                "alertas": resultado["alertas"],
                "resumen": resultado["resumen"],
            })
        salida.sort(key=lambda x: (x["estado"] != "con_observaciones", x["unidad"]))
        return salida

    def _parsear_plan_anual_subido(self, arch):
        path = db.plan_archivo_guardar(arch["nombre"], arch["contenido"])
        try:
            datos = parse_plan_anual(path)
        except Exception as exc:
            path.unlink(missing_ok=True)
            raise ValueError(f"No se pudo leer el plan anual ({exc}). Verifica que sea el "
                             "formato de plan anual del colegio.")
        if not datos.get("unidades"):
            path.unlink(missing_ok=True)
            raise ValueError("No se reconocieron unidades en el plan anual. Revisa que la tabla "
                             "tenga las columnas OA, Indicadores, Objetivos transversales, Semanas "
                             "y Objetivo de clase.")
        huella = hashlib.sha256(arch["contenido"]).hexdigest()
        return path, datos, huella

    def _previsualizar_plan_anual(self, usuario):
        if usuario["rol"] != "utp":
            return self._error(403, "Solo el equipo UTP puede subir el plan anual")
        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in ctype:
            return self._error(400, "Se espera multipart/form-data con el plan anual")
        _campos, archivos = parse_multipart(ctype, self._leer_cuerpo())
        if not archivos:
            return self._error(400, "No se recibió ningún archivo")
        arch = archivos[0]
        if not arch["nombre"].lower().endswith(".docx"):
            return self._error(400, "Sube el plan anual en formato Word (.docx)")
        try:
            path, datos, huella = self._parsear_plan_anual_subido(arch)
        except ValueError as exc:
            return self._error(422, str(exc))

        token = secrets.token_urlsafe(18)
        ahora = time.time()
        for clave, previa in list(_PREVIEWS.items()):
            if ahora - previa["ts"] > _PREVIEW_TTL:
                _PREVIEWS.pop(clave, None)
                self._borrar_archivo(previa.get("path"))
        _PREVIEWS[token] = {
            "usuario_id": usuario["id"], "ts": ahora, "path": str(path),
            "archivo": arch["nombre"], "datos": datos, "huella": huella,
        }
        return self._json(200, {
            "ok": True,
            "token": token,
            "datos": datos,
            "evaluacion": cobertura.evaluar_plan_anual(datos),
            "bases": bases_curriculares.version(),
        })

    def _guardar_plan_anual(self, usuario):
        if usuario["rol"] != "utp":
            return self._error(403, "Solo el equipo UTP puede subir el plan anual")
        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" in ctype:
            _campos, archivos = parse_multipart(ctype, self._leer_cuerpo())
            if not archivos:
                return self._error(400, "No se recibió ningún archivo")
            arch = archivos[0]
            if not arch["nombre"].lower().endswith(".docx"):
                return self._error(400, "Sube el plan anual en formato Word (.docx)")
            try:
                path, datos, huella = self._parsear_plan_anual_subido(arch)
            except ValueError as exc:
                return self._error(422, str(exc))
            archivo_nombre = arch["nombre"]
        else:
            cuerpo = json.loads(self._leer_cuerpo().decode("utf-8") or "{}")
            token = (cuerpo.get("token") or "").strip()
            previa = _PREVIEWS.get(token)
            if not previa or previa["usuario_id"] != usuario["id"]:
                return self._error(410, "La previsualización expiró. Vuelve a subir el archivo.")
            if time.time() - previa["ts"] > _PREVIEW_TTL:
                _PREVIEWS.pop(token, None)
                return self._error(410, "La previsualización expiró. Vuelve a subir el archivo.")
            path = Path(previa["path"])
            datos = previa["datos"]
            huella = previa["huella"]
            archivo_nombre = previa["archivo"]
            _PREVIEWS.pop(token, None)

        resultado = db.guardar_plan_anual(
            usuario["id"], archivo_nombre, path, "docx", huella, datos)
        if resultado.get("archivo_anterior"):
            self._borrar_archivo(resultado["archivo_anterior"], conservar=str(path))
        plan = db.obtener_plan_anual(resultado["id"])
        return self._json(200, {
            "ok": True,
            "id": resultado["id"],
            "actualizado": resultado["actualizado"],
            "plan_anual": plan,
            "evaluacion": cobertura.evaluar_plan_anual(plan.get("datos")),
        })

    def _borrar_archivo(self, ruta, conservar=None):
        """Borra un archivo solo si está dentro de data/archivos y no es el actual."""
        try:
            archivo = Path(ruta).resolve()
            archivo.relative_to(db.ARCHIVOS_DIR.resolve())
            if conservar and archivo == Path(conservar).resolve():
                return
            archivo.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass

    def _eliminar_plan_anual(self, usuario, plan_id):
        if usuario["rol"] != "utp":
            return self._error(403, "Solo el equipo UTP puede eliminar el plan anual")
        plan = db.obtener_plan_anual(plan_id)
        if not plan:
            return self._error(404, "Plan anual no encontrado")
        db.eliminar_plan_anual(plan_id)
        self._borrar_archivo(plan["archivo_ruta"])
        return self._json(200, {"ok": True, "id": plan_id})

    def _subir_calendario(self, usuario):
        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in ctype:
            return self._error(400, "Se espera multipart/form-data con el calendario")
        campos, archivos = parse_multipart(ctype, self._leer_cuerpo())
        if not archivos:
            return self._error(400, "No se recibió ningún calendario")
        arch = archivos[0]
        if not arch["nombre"].lower().endswith(".docx"):
            return self._error(400, "Sube el calendario mensual en formato Word (.docx)")

        if usuario["rol"] == "utp":
            try:
                docente_id = int(campos.get("docente_id") or 0)
            except ValueError:
                return self._error(400, "Docente inválido")
            docente = db.buscar_usuario_por_id(docente_id)
            if not docente or docente["rol"] != "profesor" or not docente.get("activo"):
                return self._error(400, "Selecciona un docente activo")
        else:
            docente = usuario
            docente_id = usuario["id"]

        path = db.plan_archivo_guardar(arch["nombre"], arch["contenido"])
        try:
            datos = parse_calendario(path, docente.get("asignaturas") or "")
        except Exception as exc:
            path.unlink(missing_ok=True)
            return self._error(422, f"No se pudo leer el calendario ({exc}).")
        if not datos.get("mes") or not datos.get("curso"):
            path.unlink(missing_ok=True)
            detalle = " ".join(datos.get("advertencias") or [])
            return self._error(422, f"No se pudo identificar mes y curso. {detalle}".strip())
        if not datos.get("evaluaciones"):
            path.unlink(missing_ok=True)
            return self._error(422, "No se detectaron evaluaciones en el calendario.")

        huella = hashlib.sha256(arch["contenido"]).hexdigest()
        resultado = db.guardar_calendario(
            docente_id, datos["mes"], datos["curso"], arch["nombre"], path, huella,
            datos["evaluaciones"],
        )
        return self._json(200, {
            "ok": True,
            "actualizada": resultado["actualizada"],
            "calendario": resultado["calendario"],
            "advertencias": datos.get("advertencias") or [],
        })

    def _subir_planificacion(self, usuario, plan_previo=None):
        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in ctype:
            return self._error(400, "Se espera multipart/form-data con el archivo")
        campos, archivos = parse_multipart(ctype, self._leer_cuerpo())
        if not archivos:
            return self._error(400, "No se recibió ningún archivo")
        arch = archivos[0]
        tipo = tipo_archivo(arch["nombre"])
        if not tipo:
            return self._error(400, "Formato no soportado. Sube el archivo Word (.docx) o PDF de la planificación.")

        # Una corrección siempre pertenece al docente dueño del plan original.
        docente_seleccionado = int(campos.get("usuario_id") or 0) or None
        if plan_previo:
            prof_id = plan_previo["usuario_id"]
        elif usuario["rol"] == "utp":
            prof_id = docente_seleccionado or usuario["id"]
        else:
            prof_id = usuario["id"]

        path = db.plan_archivo_guardar(arch["nombre"], arch["contenido"])
        try:
            datos = parsear_archivo(path, tipo)
        except Exception as exc:
            path.unlink(missing_ok=True)
            return self._error(422, f"No se pudo leer la planificación ({exc}). "
                                    "Verifica que sea el formato 'Planificación por unidad'.")

        datos["evaluaciones"] = cronograma.conservar_control_evaluaciones(
            [], datos.get("evaluaciones") or []
        )

        if not plan_previo:
            coincidencias = _detectar_plan_existente(usuario, docente_seleccionado, datos)
            if len(coincidencias) > 1:
                path.unlink(missing_ok=True)
                return self._error(
                    409,
                    "Hay más de una planificación posible para esta unidad. "
                    "Abre la planificación correcta y usa «Subir corrección» para no crear un duplicado.",
                )
            if coincidencias:
                plan_previo = coincidencias[0]
                prof_id = plan_previo["usuario_id"]

        profesor = db.buscar_usuario_por_id(prof_id) or usuario
        # docente: prioridad al registrado en el archivo; respaldo usuario del sistema
        if not datos.get("docente_nombre"):
            datos["docente_nombre"] = profesor["nombre"]

        if plan_previo:
            # Reemplazar el contenido del mismo registro; no insertar otra deuda.
            plan_id = plan_previo["id"]
            datos["evaluaciones"] = cronograma.conservar_control_evaluaciones(
                plan_previo.get("evaluaciones") or [], datos.get("evaluaciones") or []
            )
            db.actualizar_plan(
                plan_id,
                archivo_nombre=arch["nombre"],
                archivo_ruta=str(path),
                archivo_tipo=tipo,
                estado="enviada",
                mensaje_utp="",
                **datos,
            )
        else:
            plan_id = db.guardar_planificacion(prof_id, arch["nombre"], path, tipo, datos)
        plan = db.obtener_plan(plan_id)

        # análisis automático inmediato (recomendación; nunca aprueba solo)
        resultado = analyzer.analizar(plan)
        db.actualizar_plan(plan_id, estado="en_analisis", **{
            "puntaje": resultado["puntaje"],
            "recomendacion": resultado["recomendacion"],
            "analisis": resultado,
            "analizado_en": __import__("time").time(),
        })
        db.actualizar_plan(plan_id, estado="enviada")
        if plan_previo:
            puntaje_anterior = plan_previo.get("puntaje")
            comparacion = (f"{puntaje_anterior} → {resultado['puntaje']}/100"
                           if puntaje_anterior is not None
                           else f"sin análisis previo → {resultado['puntaje']}/100")
            detalle = f"Versión {plan_previo['version'] + 1} enviada: {arch['nombre']}. Análisis: {comparacion}."
            if plan_previo.get("mensaje_utp"):
                detalle += f" Observación atendida: {plan_previo['mensaje_utp']}"
            db.nueva_version(plan_id, "nueva_version", detalle, profesor["nombre"])

        # notificaciones
        if plan_previo:
            asunto = f"PlanCurric: nueva versión de planificación ({datos.get('nombre_unidad') or arch['nombre']})"
            cuerpo_msg = (f"El docente {profesor['nombre']} reenvió su planificación "
                          f"'{datos.get('nombre_unidad') or arch['nombre']}' "
                          f"({datos.get('asignatura') or '—'}, {datos.get('curso') or '—'}). "
                          f"Análisis automático: {resultado['puntaje']}/100 — "
                          f"recomendación: {resultado['recomendacion_txt']}")
        else:
            asunto = f"PlanCurric: nueva planificación recibida de {profesor['nombre']}"
            cuerpo_msg = (f"El docente {profesor['nombre']} ({profesor['email']}) envió la planificación "
                          f"'{datos.get('nombre_unidad') or arch['nombre']}' "
                          f"({datos.get('asignatura') or '—'}, {datos.get('curso') or '—'}). "
                          f"Análisis automático: {resultado['puntaje']}/100 — "
                          f"recomendación: {resultado['recomendacion_txt']}")
        for utp in [u for u in db.listar_usuarios() if u["rol"] == "utp"]:
            nid = db.registrar_notificacion(plan_id, utp["email"], asunto, cuerpo_msg)
            estado, detalle = emails.enviar(utp["email"], asunto, cuerpo_msg, plan_id)
            db.marcar_notificacion(nid, estado, detalle)

        email_docente = None
        if usuario["rol"] == "utp" and profesor.get("rol") == "profesor" and profesor.get("email"):
            cfg = emails.cargar_config()
            utp_nombre = (cfg.get("utp_nombre") or usuario.get("nombre") or "Jefa/jefe UTP").strip()
            utp_email = (cfg.get("utp_email") or usuario.get("email") or "").strip()
            firma = (cfg.get("firma") or "Equipo Técnico Pedagógico (UTP)").strip()
            unidad_txt = datos.get("nombre_unidad") or arch["nombre"]
            asunto_doc = (
                f"PlanCurric: actualización de tu planificación ({unidad_txt})"
                if plan_previo
                else f"PlanCurric: recibimos tu planificación ({unidad_txt})"
            )
            cuerpo_doc = (
                f"Estimado/a {profesor['nombre']},\n\n"
                f"Recibimos {'la nueva versión de ' if plan_previo else ''}tu planificación "
                f"'{unidad_txt}' ({datos.get('asignatura') or '—'}, {datos.get('curso') or '—'}).\n\n"
                "Quedó registrada y será revisada por UTP. Si necesitas hacer ajustes, "
                "te avisaremos por este mismo correo.\n\n"
                f"Saludos,\n{utp_nombre}" + (f" ({utp_email})" if utp_email else "") + f"\n{firma}"
            )

            nid_doc = db.registrar_notificacion(plan_id, profesor["email"], asunto_doc, cuerpo_doc)
            estado_doc, detalle_doc = emails.enviar(
                profesor["email"], asunto_doc, cuerpo_doc, plan_id,
                reply_to=utp_email, sender_name=utp_nombre, destino_nombre=profesor["nombre"],
            )
            db.marcar_notificacion(nid_doc, estado_doc, detalle_doc)
            email_docente = {"destino": profesor["email"], "estado": estado_doc, "detalle": detalle_doc}

        return self._json(200, {
            "ok": True, "id": plan_id,
            "actualizada": bool(plan_previo),
            "planificacion": db.obtener_plan(plan_id),
            "analisis": resultado,
            "email_docente": email_docente,
        })

    def _decidir(self, usuario, plan, cuerpo):
        accion = (cuerpo.get("accion") or "").strip()
        mensaje = (cuerpo.get("mensaje") or "").strip()
        docente_id = cuerpo.get("usuario_id") or cuerpo.get("docente_id")
        if docente_id:
            try:
                profesor = db.buscar_usuario_por_id(int(docente_id))
            except (TypeError, ValueError):
                return self._error(400, "Docente inválido")
            if not profesor or profesor.get("rol") != "profesor":
                return self._error(400, "Selecciona un docente válido para enviar el correo")
            if plan["usuario_id"] != profesor["id"]:
                cambios = {"usuario_id": profesor["id"]}
                nombre_actual = (plan.get("docente_nombre") or "").strip().lower()
                if not nombre_actual or nombre_actual in ("por asignar", "[nombre del docente]"):
                    cambios["docente_nombre"] = profesor["nombre"]
                db.actualizar_plan(plan["id"], **cambios)
                plan = db.obtener_plan(plan["id"])
        else:
            profesor = db.buscar_usuario_por_id(plan["usuario_id"])
            if not profesor:
                return self._error(404, "Docente no encontrado")
            if profesor.get("rol") != "profesor":
                return self._error(
                    400,
                    "Esta planificación no tiene un docente asignado (pertenece a UTP). "
                    "Selecciona al docente destinatario antes de enviar el correo.",
                )

        cfg = emails.cargar_config()
        utp_nombre = (cfg.get("utp_nombre") or usuario.get("nombre") or "Jefa/jefe UTP").strip()
        utp_email = (cfg.get("utp_email") or usuario.get("email") or "").strip()

        if accion == "aprobar":
            db.actualizar_plan(plan["id"], estado="aprobada", mensaje_utp=mensaje)
            db.nueva_version(plan["id"], "aprobada",
                             f"Aprobada por UTP ({plan['puntaje'] or 0}/100)"
                             + (f": {mensaje}" if mensaje else ""), usuario["nombre"])
            asunto = cfg.get("asunto_aprobacion", "PlanCurric: tu planificación fue aprobada")
            cuerpo_msg = (f"Estimado/a {profesor['nombre']},\n\n"
                          f"Tu planificación '{plan['nombre_unidad']}' "
                          f"({plan['asignatura']}, {plan['curso']}) fue aprobada por UTP.\n\n"
                          + (f"Mensaje de UTP:\n{mensaje}\n\n" if mensaje else "")
                          + "Ya puedes comenzar a registrar el avance de cada clase en el sistema.\n\n"
                          + f"Saludos,\n{utp_nombre}"
                          + (f" ({utp_email})" if utp_email else "") + "\n"
                          + cfg.get("firma", "Equipo Técnico Pedagógico (UTP)"))
            estado_plan = "aprobada"
        elif accion == "observar":
            modo = (cuerpo.get("modo") or "").strip().lower()
            if modo not in ("propio", "sistema", "combinado"):
                modo = "combinado" if mensaje else "sistema"
            if modo in ("propio", "combinado") and not mensaje:
                return self._error(400, "Escribe tu mensaje o elige enviar solo el mensaje del sistema")
            db.actualizar_plan(plan["id"], estado="observada", mensaje_utp=mensaje)
            db.nueva_version(plan["id"], "observada",
                             f"Requiere retroalimentación ({modo}): "
                             + (mensaje or "mensaje del sistema"), usuario["nombre"])
            asunto = cfg.get("asunto_observaciones", "PlanCurric: ajustes en tu planificación")
            analisis = plan.get("analisis") or {}
            firma = (cfg.get("firma") or "Equipo Técnico Pedagógico (UTP)").strip()
            nombre_doc = analyzer._nombre_presentacion(
                profesor.get("nombre") or plan.get("docente_nombre") or "")
            saludo = f"Estimado/a {nombre_doc}:" if nombre_doc else "Estimado/a docente:"
            unidad = (plan.get("nombre_unidad") or "").strip()
            detalle_plan = ", ".join(x for x in (plan.get("asignatura"), plan.get("curso")) if x)
            intro = "Recibimos tu planificación"
            if unidad:
                intro += f' "{unidad}"'
            if detalle_plan:
                intro += f" ({detalle_plan})"
            intro += "."

            partes = [saludo, "", intro]
            if modo in ("propio", "combinado") and mensaje:
                etiqueta = "Mensaje de UTP:\n" if modo == "combinado" else ""
                partes += ["", etiqueta + mensaje]
            if modo in ("sistema", "combinado"):
                bloques = analyzer.bloques_retroalimentacion(analisis, plan)
                if bloques:
                    partes += [""] + analyzer.lineas_bloques(bloques)
            partes += ["", "Cuando tengas estos ajustes, vuelve a subir la planificación y la revisamos.",
                       "Si algo no queda claro, responde este correo y lo vemos juntos.",
                       "", "Saludos,", utp_nombre]
            if utp_email:
                partes.append(utp_email)
            partes.append(firma)
            cuerpo_msg = "\n".join(partes)
            estado_plan = "observada"
        else:
            return self._error(400, "Acción inválida (aprobar | observar)")

        # Asunto único por unidad: evita que Gmail agrupe o marque como duplicado
        # un mismo asunto repetido a varios docentes.
        unidad_txt = (plan.get("nombre_unidad") or "").strip()
        if unidad_txt and unidad_txt.lower() not in asunto.lower():
            asunto = f"{asunto} — {unidad_txt}"

        nid = db.registrar_notificacion(plan["id"], profesor["email"], asunto, cuerpo_msg)
        estado_env, detalle = emails.enviar(
            profesor["email"], asunto, cuerpo_msg, plan["id"],
            reply_to=utp_email, sender_name=utp_nombre, destino_nombre=profesor["nombre"],
        )
        db.marcar_notificacion(nid, estado_env, detalle)
        return self._json(200, {
            "ok": True,
            "estado": estado_plan,
            "email": {
                "estado": estado_env,
                "detalle": detalle,
                "destino": profesor["email"],
                "docente_nombre": profesor["nombre"],
            },
        })

    def _reanalizar(self, plan, usuario):
        resultado = analyzer.analizar(plan)
        db.actualizar_plan(plan["id"], **{
            "puntaje": resultado["puntaje"],
            "recomendacion": resultado["recomendacion"],
            "analisis": resultado,
            "analizado_en": __import__("time").time(),
        })
        db.nueva_version(plan["id"], "analisis", f"Reanálisis: {resultado['puntaje']}/100 — {resultado['recomendacion']}", usuario["nombre"])
        return self._json(200, {"ok": True, "analisis": resultado})

    def _editar(self, usuario, plan, cuerpo):
        campos = {k: cuerpo[k] for k in (
            "asignatura", "curso", "docente_nombre", "nombre_unidad", "fecha_inicio",
            "fecha_cierre", "cantidad_clases", "oa_basales", "oat", "ruta",
            "estrategias", "materiales", "evaluaciones") if k in cuerpo}
        if cuerpo.get("usuario_id"):
            try:
                doc_id = int(cuerpo["usuario_id"])
            except (TypeError, ValueError):
                return self._error(400, "Docente inválido")
            doc = db.buscar_usuario_por_id(doc_id)
            if not doc or doc.get("rol") != "profesor":
                return self._error(400, "Selecciona un docente válido")
            campos["usuario_id"] = doc["id"]
        if not campos:
            return self._error(400, "Sin cambios")
        db.actualizar_plan(plan["id"], **campos)
        plan2 = db.obtener_plan(plan["id"])
        resultado = analyzer.analizar(plan2)
        db.actualizar_plan(plan["id"], **{
            "puntaje": resultado["puntaje"],
            "recomendacion": resultado["recomendacion"],
            "analisis": resultado,
            "analizado_en": __import__("time").time(),
        })
        db.nueva_version(plan["id"], "editada", "Campos corregidos desde el sistema (reanálisis automático)", usuario["nombre"])
        return self._json(200, {"ok": True, "analisis": resultado, "planificacion": db.obtener_plan(plan["id"])})

    def _editar_evaluacion_calendario(self, usuario, calendario, cuerpo):
        evaluacion_id = str(cuerpo.get("evaluacion_id") or "").strip()
        if not evaluacion_id:
            return self._error(400, "Indica la evaluación que deseas actualizar")
        actual = next(
            (item for item in calendario.get("evaluaciones") or [] if item["evaluacion_id"] == evaluacion_id),
            None,
        )
        if not actual:
            return self._error(404, "Evaluación no encontrada")
        fecha_entrada = cuerpo.get("fecha", actual.get("fecha") or "")
        fecha = cronograma.normalizar_fecha(fecha_entrada)
        if str(fecha_entrada or "").strip() and not fecha:
            return self._error(400, "Fecha inválida. Usa el formato AAAA-MM-DD o DD/MM/AAAA")
        realizada = cuerpo.get("realizada", actual.get("realizada", False))
        if not isinstance(realizada, bool):
            return self._error(400, "El estado de realizada debe ser verdadero o falso")
        if not db.actualizar_evaluacion_calendario(calendario["id"], evaluacion_id, fecha, realizada):
            return self._error(404, "Evaluación no encontrada")
        return self._json(200, {
            "ok": True,
            "evaluacion": {
                "evaluacion_id": evaluacion_id, "fecha": fecha,
                "asignatura": actual["asignatura"], "descripcion": actual["descripcion"],
                "realizada": realizada,
            },
            "calendario": db.obtener_calendario(calendario["id"]),
        })

    def _editar_evaluacion(self, usuario, plan, cuerpo):
        evaluacion_id = str(cuerpo.get("evaluacion_id") or "").strip()
        if not evaluacion_id:
            return self._error(400, "Indica la evaluación que deseas actualizar")
        evaluaciones = cronograma.conservar_control_evaluaciones(
            plan.get("evaluaciones") or [], plan.get("evaluaciones") or []
        )
        evaluacion = next((item for item in evaluaciones if item["id"] == evaluacion_id), None)
        if not evaluacion:
            return self._error(404, "Evaluación no encontrada")
        fecha_entrada = cuerpo.get("fecha", evaluacion.get("fecha") or "")
        fecha = cronograma.normalizar_fecha(fecha_entrada)
        if str(fecha_entrada or "").strip() and not fecha:
            return self._error(400, "Fecha inválida. Usa el formato AAAA-MM-DD o DD/MM/AAAA")
        realizada = cuerpo.get("realizada", evaluacion.get("realizada", False))
        if not isinstance(realizada, bool):
            return self._error(400, "El estado de realizada debe ser verdadero o falso")
        evaluacion["fecha"] = fecha
        evaluacion["realizada"] = realizada
        db.actualizar_plan(plan["id"], evaluaciones=evaluaciones)
        detalle = f"Fecha: {fecha or 'sin fecha'}; {'realizada' if realizada else 'pendiente'}"
        db.registrar_evento(plan["id"], "evaluacion", detalle, usuario["nombre"])
        return self._json(200, {"ok": True, "evaluacion": evaluacion, "planificacion": db.obtener_plan(plan["id"])})

    def _avance(self, usuario, plan, cuerpo):
        if plan["estado"] not in ("aprobada", "en_ejecucion"):
            return self._error(409, "El avance solo se registra en planificaciones aprobadas o en ejecución.")
        ruta = plan.get("ruta") or []
        ejecutadas = sorted({int(i) for i in (cuerpo.get("ejecutadas") or []) if 0 <= int(i) < len(ruta)})
        pct = round(100 * len(ejecutadas) / len(ruta), 1) if ruta else 0
        estado = plan["estado"]
        if estado == "aprobada" and pct > 0:
            estado = "en_ejecucion"
            db.nueva_version(plan["id"], "ejecucion", "Registro de avance iniciado", usuario["nombre"])
        elif estado == "en_ejecucion" and pct >= 100:
            db.nueva_version(plan["id"], "avance", "Avance registrado al 100% — pendiente cierre por UTP", usuario["nombre"])
        db.actualizar_plan(plan["id"], filas_ejecutadas=ejecutadas, porcentaje_avance=pct,
                           avance_actualizado_en=__import__("time").time(), estado=estado)
        return self._json(200, {"ok": True, "porcentaje_avance": pct, "estado": estado,
                                "filas_ejecutadas": ejecutadas})

    def _revision(self, usuario, plan, cuerpo):
        tipo = (cuerpo.get("tipo") or "").strip()
        estado = (cuerpo.get("estado") or "").strip()
        if tipo not in db.TIPOS_REVISION:
            return self._error(400, "Tipo de revisión inválido")
        if estado not in ("pendiente", "aprobado", "no_aprobado"):
            return self._error(400, "Estado de revisión inválido")
        revisiones = db.guardar_revision(plan["id"], tipo, estado, usuario["nombre"])
        etiquetas = {
            "presencial": "Revisión presencial",
            "cuadernos": "Cuadernos",
            "libro_clases": "Libro de clases",
            "clases": "Clases realizadas",
            "evaluaciones": "Evaluaciones realizadas",
        }
        estados = {"pendiente": "Pendiente", "aprobado": "Aprobado", "no_aprobado": "No aprobado"}
        db.registrar_evento(
            plan["id"], "revision",
            f"{etiquetas[tipo]}: {estados[estado]}", usuario["nombre"],
        )
        return self._json(200, {"ok": True, "revisiones": revisiones})

    # -------------------------------------------------------------- bandeja IMAP
    def _revisar_bandeja(self, usuario):
        try:
            correos = emails.revisar_bandeja(max_correos=25, solo_no_leidos=False)
        except RuntimeError as exc:
            return self._error(400, str(exc))
        except Exception as exc:
            return self._error(502, f"No se pudo conectar a la casilla: {exc}")

        importadas, sin_coincidencia, revisados = [], [], []
        for correo in correos:
            if not correo["adjuntos"]:
                revisados.append({"remitente": correo["remitente"], "asunto": correo["asunto"],
                                  "resultado": "sin adjuntos docx/pdf"})
                continue
            profesor = db.buscar_usuario_por_email(correo["remitente"])
            for adj in correo["adjuntos"]:
                tipo = tipo_archivo(adj["nombre"])
                if not tipo:
                    continue
                remitente = (correo.get("remitente") or "").strip().lower().encode("utf-8")
                huella = hashlib.sha256(remitente + b"\0" + adj["contenido"]).hexdigest()
                if db.huella_ya_importada(huella):
                    revisados.append({"remitente": correo["remitente"], "asunto": correo["asunto"],
                                      "resultado": f"{adj['nombre']}: ya importado antes"})
                    continue
                if not profesor:
                    sin_coincidencia.append({
                        "remitente": correo["remitente"], "archivo": adj["nombre"],
                        "detalle": "El remitente no está registrado en el sistema. "
                                   "Regístralo en 'Profesores' e importa el archivo manualmente.",
                    })
                    continue
                path = db.plan_archivo_guardar(adj["nombre"], adj["contenido"])
                try:
                    datos = parsear_archivo(path, tipo)
                except Exception:
                    sin_coincidencia.append({"remitente": correo["remitente"], "archivo": adj["nombre"],
                                             "detalle": "No se pudo leer el archivo"})
                    continue
                if not datos.get("docente_nombre"):
                    datos["docente_nombre"] = profesor["nombre"]
                datos["evaluaciones"] = cronograma.conservar_control_evaluaciones(
                    [], datos.get("evaluaciones") or []
                )
                plan_id = db.guardar_planificacion_importada(
                    profesor["id"], adj["nombre"], path, tipo, datos, huella
                )
                if plan_id is None:
                    path.unlink(missing_ok=True)
                    revisados.append({"remitente": correo["remitente"], "asunto": correo["asunto"],
                                      "resultado": f"{adj['nombre']}: ya importado antes"})
                    continue
                plan = db.obtener_plan(plan_id)
                resultado = analyzer.analizar(plan)
                import time as _t
                db.actualizar_plan(plan_id, estado="en_analisis", **{
                    "puntaje": resultado["puntaje"], "recomendacion": resultado["recomendacion"],
                    "analisis": resultado, "analizado_en": _t.time()})
                db.actualizar_plan(plan_id, estado="enviada")
                # confirmación al profesor
                cfg = emails.cargar_config()
                asunto = "PlanCurric: recibimos tu planificación"
                cuerpo_msg = (f"Estimado/a {profesor['nombre']},\n\nLa planificación '{adj['nombre']}' "
                              f"fue importada al sistema desde la casilla de UTP.\n\n"
                              f"Análisis automático: {resultado['puntaje']}/100.\n"
                              f"Recomendación: {resultado['recomendacion_txt']}\n\n"
                              "La revisión final la realiza UTP; recibirás un correo con el resultado.\n\n"
                              + cfg.get("firma", "Equipo Técnico Pedagógico (UTP)"))
                nid = db.registrar_notificacion(plan_id, profesor["email"], asunto, cuerpo_msg)
                estado_env, detalle = emails.enviar(profesor["email"], asunto, cuerpo_msg, plan_id)
                db.marcar_notificacion(nid, estado_env, detalle)
                importadas.append({"remitente": correo["remitente"], "archivo": adj["nombre"],
                                   "plan_id": plan_id, "puntaje": resultado["puntaje"]})

        return self._json(200, {"ok": True, "correos_revisados": len(correos),
                                "importadas": importadas, "sin_coincidencia": sin_coincidencia,
                                "otros": revisados})

    # -------------------------------------------------------------- estáticos
    def _archivo_estatico(self, nombre_rel):
        nombre_rel = nombre_rel or "index.html"
        path = (WEB_DIR / nombre_rel).resolve()
        if not str(path).startswith(str(WEB_DIR.resolve())) or not path.is_file():
            return self._error(404, "No encontrado")
        data = path.read_bytes()
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        sys.stdout.write("[http] %s\n" % (fmt % args))


# ------------------------------------------------------------------ arranque

def seed_inicial():
    if not [u for u in db.listar_usuarios(solo_activos=False) if u["rol"] == "utp"]:
        db.crear_usuario("Jefa/jefe UTP", "utp@colegio.cl", "utp", "utp2026", usuario="utp")
        print(">>> Usuario UTP inicial creado: usuario 'utp' / contraseña 'utp2026' (cámbiala en Profesores)")
    if not [u for u in db.listar_usuarios(solo_activos=False) if u["rol"] == "profesor"]:
        db.crear_usuario("Profesor de ejemplo", "profesor@colegio.cl", "profesor", "profe2026",
                         asignaturas="Lengua y Literatura", usuario="profesor")
        print(">>> Profesor de ejemplo creado: usuario 'profesor' / contraseña 'profe2026'")


def main():
    cfg = emails.cargar_config()
    puerto = int(cfg.get("puerto", 8765))
    seed_inicial()
    server = ThreadingHTTPServer(("0.0.0.0", puerto), Handler)
    stop_event, hilo = alertas.iniciar_verificador()
    try:
        print("=" * 62)
        print("  PlanCurric — Sistema de Planificaciones para UTP")
        print(f"  http://localhost:{puerto}  (en la red: http://<IP-del-PC>:{puerto})")
        print("=" * 62)
        if not cfg["smtp"].get("host"):
            print("  * Sin SMTP configurado: los correos se guardan en data/outbox/*.eml")
        if not cfg["imap"].get("host"):
            print("  * Sin IMAP configurado: usa 'Subir archivo' para cargar planificaciones")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  PlanCurric detenido.")
    finally:
        stop_event.set()
        hilo.join(timeout=2)
        server.server_close()


if __name__ == "__main__":
    main()
