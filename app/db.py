# -*- coding: utf-8 -*-
"""
PlanCurric - Capa de base de datos (SQLite).
Usuarios, sesiones, planificaciones, versiones, análisis, avance y notificaciones.
"""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
ARCHIVOS_DIR = DATA_DIR / "archivos"
OUTBOX_DIR = DATA_DIR / "outbox"
DB_PATH = DATA_DIR / "plancurric.db"

for d in (DATA_DIR, ARCHIVOS_DIR, OUTBOX_DIR):
    d.mkdir(parents=True, exist_ok=True)

_lock = threading.Lock()


def get_conn():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()


def new_password_record(password: str):
    salt = secrets.token_hex(16)
    return salt, _hash_password(password, salt)


SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    rol TEXT NOT NULL CHECK (rol IN ('utp', 'profesor')),
    usuario TEXT UNIQUE,
    password_salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    asignaturas TEXT DEFAULT '',
    activo INTEGER DEFAULT 1,
    creado_en REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sesiones (
    token TEXT PRIMARY KEY,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    creado_en REAL NOT NULL,
    expira_en REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS planificaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    archivo_nombre TEXT NOT NULL,
    archivo_ruta TEXT NOT NULL,
    archivo_tipo TEXT NOT NULL,
    asignatura TEXT,
    curso TEXT,
    docente_nombre TEXT,
    nombre_unidad TEXT,
    fecha_inicio TEXT,
    fecha_cierre TEXT,
    cantidad_clases INTEGER,
    oa_basales TEXT DEFAULT '[]',
    oat TEXT DEFAULT '[]',
    ruta TEXT DEFAULT '[]',
    estrategias TEXT DEFAULT '[]',
    materiales TEXT DEFAULT '',
    evaluaciones TEXT DEFAULT '[]',
    estado TEXT NOT NULL DEFAULT 'enviada'
        CHECK (estado IN ('enviada','en_analisis','observada','aprobada','en_ejecucion','cerrada','borrador')),
    estado_antes_ejecucion TEXT,
    puntaje INTEGER,
    recomendacion TEXT,
    analisis TEXT,
    analizado_en REAL,
    mensaje_utp TEXT,
    porcentaje_avance REAL DEFAULT 0,
    filas_ejecutadas TEXT DEFAULT '[]',
    avance_actualizado_en REAL,
    version INTEGER DEFAULT 1,
    creado_en REAL NOT NULL,
    actualizado_en REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS versiones_plan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES planificaciones(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    evento TEXT NOT NULL,
    detalle TEXT,
    actor TEXT,
    creado_en REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS revisiones_plan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES planificaciones(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL CHECK (tipo IN ('presencial','cuadernos','libro_clases','clases','evaluaciones')),
    estado TEXT NOT NULL DEFAULT 'pendiente'
        CHECK (estado IN ('pendiente','aprobado','no_aprobado')),
    actualizado_en REAL,
    actualizado_por TEXT,
    UNIQUE (plan_id, tipo)
);

CREATE TABLE IF NOT EXISTS notificaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER REFERENCES planificaciones(id) ON DELETE SET NULL,
    destino TEXT NOT NULL,
    asunto TEXT NOT NULL,
    cuerpo TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente','enviada','outbox','error','omitido')),
    detalle TEXT,
    creado_en REAL NOT NULL,
    enviado_en REAL
);

CREATE TABLE IF NOT EXISTS correos_importados (
    huella TEXT PRIMARY KEY,
    plan_id INTEGER,
    creado_en REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS planes_anuales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    anio INTEGER,
    asignatura TEXT NOT NULL,
    cursos TEXT NOT NULL,
    archivo_nombre TEXT NOT NULL,
    archivo_ruta TEXT NOT NULL,
    archivo_tipo TEXT NOT NULL,
    huella TEXT NOT NULL,
    datos TEXT NOT NULL DEFAULT '{}',
    diagnostico TEXT NOT NULL DEFAULT '{}',
    creado_en REAL NOT NULL,
    actualizado_en REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_planes_anuales_asig ON planes_anuales (asignatura, cursos);

CREATE TABLE IF NOT EXISTS calendarios_evaluacion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    mes TEXT NOT NULL,
    curso TEXT NOT NULL,
    archivo_nombre TEXT NOT NULL,
    archivo_ruta TEXT NOT NULL,
    huella TEXT NOT NULL,
    creado_en REAL NOT NULL,
    actualizado_en REAL NOT NULL,
    UNIQUE (usuario_id, mes, curso)
);

CREATE TABLE IF NOT EXISTS evaluaciones_calendario (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    calendario_id INTEGER NOT NULL REFERENCES calendarios_evaluacion(id) ON DELETE CASCADE,
    evaluacion_id TEXT NOT NULL,
    fecha TEXT NOT NULL,
    asignatura TEXT NOT NULL,
    descripcion TEXT NOT NULL DEFAULT '',
    realizada INTEGER NOT NULL DEFAULT 0,
    UNIQUE (calendario_id, evaluacion_id)
);

CREATE TABLE IF NOT EXISTS alertas_calendario (
    clave TEXT PRIMARY KEY,
    calendario_id INTEGER NOT NULL REFERENCES calendarios_evaluacion(id) ON DELETE CASCADE,
    evaluacion_id TEXT NOT NULL,
    fecha TEXT NOT NULL,
    dias_restantes INTEGER NOT NULL,
    creado_en REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS alertas_evaluacion (
    clave TEXT PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES planificaciones(id) ON DELETE CASCADE,
    evaluacion_id TEXT NOT NULL,
    fecha TEXT NOT NULL,
    dias_restantes INTEGER NOT NULL,
    creado_en REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS plantillas_observacion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL,          -- autor (UTP)
    titulo TEXT NOT NULL,
    texto TEXT NOT NULL,
    categoria TEXT DEFAULT '',            -- p.ej. 'objetivos', 'evaluacion', 'formato'
    creado TEXT NOT NULL                  -- ISO
);

CREATE TABLE IF NOT EXISTS api_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,      -- sha256 del token; el token en claro se muestra una sola vez
    usuario_id INTEGER NOT NULL,
    activo INTEGER NOT NULL DEFAULT 1,
    creado TEXT NOT NULL,
    ultimo_uso TEXT
);
"""

with _lock:
    conn = get_conn()
    conn.executescript(SCHEMA)
    # Migra bases existentes cuyo CHECK de revisiones_plan no incluía las nuevas acciones.
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='revisiones_plan'"
    ).fetchone()
    if row and ("'clases'" not in row["sql"] or "'evaluaciones'" not in row["sql"]):
        conn.executescript("""
            ALTER TABLE revisiones_plan RENAME TO revisiones_plan_old;
            CREATE TABLE revisiones_plan (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_id INTEGER NOT NULL REFERENCES planificaciones(id) ON DELETE CASCADE,
                tipo TEXT NOT NULL CHECK (tipo IN ('presencial','cuadernos','libro_clases','clases','evaluaciones')),
                estado TEXT NOT NULL DEFAULT 'pendiente'
                    CHECK (estado IN ('pendiente','aprobado','no_aprobado')),
                actualizado_en REAL,
                actualizado_por TEXT,
                UNIQUE (plan_id, tipo)
            );
            INSERT INTO revisiones_plan (id,plan_id,tipo,estado,actualizado_en,actualizado_por)
                SELECT id,plan_id,tipo,estado,actualizado_en,actualizado_por FROM revisiones_plan_old;
            DROP TABLE revisiones_plan_old;
        """)
    # Migra bases existentes cuyo CHECK de notificaciones no incluía 'omitido'.
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='notificaciones'"
    ).fetchone()
    if row and "'omitido'" not in row["sql"]:
        conn.executescript("""
            ALTER TABLE notificaciones RENAME TO notificaciones_old;
            CREATE TABLE notificaciones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_id INTEGER REFERENCES planificaciones(id) ON DELETE SET NULL,
                destino TEXT NOT NULL,
                asunto TEXT NOT NULL,
                cuerpo TEXT NOT NULL,
                estado TEXT NOT NULL DEFAULT 'pendiente'
                    CHECK (estado IN ('pendiente','enviada','outbox','error','omitido')),
                detalle TEXT,
                creado_en REAL NOT NULL,
                enviado_en REAL
            );
            INSERT INTO notificaciones (id,plan_id,destino,asunto,cuerpo,estado,detalle,creado_en,enviado_en)
                SELECT id,plan_id,destino,asunto,cuerpo,estado,detalle,creado_en,enviado_en
                FROM notificaciones_old;
            DROP TABLE notificaciones_old;
        """)
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- usuarios

def crear_usuario(nombre, email, rol, password, asignaturas="", usuario=None):
    conn = get_conn()
    if not usuario:
        usuario = email.split("@")[0]
    salt, h = new_password_record(password)
    try:
        cur = conn.execute(
            "INSERT INTO usuarios (nombre,email,rol,usuario,password_salt,password_hash,asignaturas,creado_en) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (nombre, email.strip().lower(), rol, usuario.strip().lower(), salt, h, asignaturas, time.time()),
        )
        conn.commit()
        uid = cur.lastrowid
    except sqlite3.IntegrityError:
        uid = None
    finally:
        conn.close()
    return uid


def buscar_usuario_por_email(email):
    conn = get_conn()
    row = conn.execute("SELECT * FROM usuarios WHERE email=?", (email.strip().lower(),)).fetchone()
    conn.close()
    return dict(row) if row else None


def buscar_usuario_por_id(uid):
    conn = get_conn()
    row = conn.execute("SELECT * FROM usuarios WHERE id=?", (uid,)).fetchone()
    conn.close()
    return dict(row) if row else None


def listar_usuarios(solo_activos=True):
    conn = get_conn()
    q = "SELECT id,nombre,email,rol,usuario,asignaturas,activo,creado_en FROM usuarios"
    if solo_activos:
        q += " WHERE activo=1"
    rows = conn.execute(q + " ORDER BY rol DESC, nombre").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def actualizar_usuario(uid, **campos):
    permitidos = {"nombre", "email", "rol", "asignaturas", "activo", "usuario"}
    sets, vals = [], []
    for k, v in campos.items():
        if k in permitidos:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        return False
    conn = get_conn()
    conn.execute(f"UPDATE usuarios SET {', '.join(sets)} WHERE id=?", (*vals, uid))
    conn.commit()
    conn.close()
    return True


def cambiar_password(uid, password):
    salt, h = new_password_record(password)
    conn = get_conn()
    conn.execute("UPDATE usuarios SET password_salt=?, password_hash=? WHERE id=?", (salt, h, uid))
    conn.commit()
    conn.close()


def autenticar(usuario, password):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM usuarios WHERE (usuario=? OR email=?) AND activo=1",
        (usuario.strip().lower(), usuario.strip().lower()),
    ).fetchone()
    conn.close()
    if not row:
        return None
    if _hash_password(password, row["password_salt"]) == row["password_hash"]:
        return dict(row)
    return None


# ---------------------------------------------------------------- sesiones

def crear_sesion(usuario_id, dias=14):
    token = secrets.token_hex(32)
    conn = get_conn()
    conn.execute(
        "INSERT INTO sesiones (token,usuario_id,creado_en,expira_en) VALUES (?,?,?,?)",
        (token, usuario_id, time.time(), time.time() + dias * 86400),
    )
    conn.commit()
    conn.close()
    return token


def usuario_de_sesion(token):
    if not token:
        return None
    conn = get_conn()
    row = conn.execute(
        "SELECT u.* FROM sesiones s JOIN usuarios u ON u.id=s.usuario_id WHERE s.token=? AND s.expira_en>? AND u.activo=1",
        (token, time.time()),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def cerrar_sesion(token):
    conn = get_conn()
    conn.execute("DELETE FROM sesiones WHERE token=?", (token,))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- plantillas de observación

def _ahora_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def listar_plantillas(categoria=None):
    conn = get_conn()
    if categoria:
        rows = conn.execute(
            "SELECT id,usuario_id,titulo,texto,categoria,creado FROM plantillas_observacion "
            "WHERE categoria=? ORDER BY titulo COLLATE NOCASE, id", (categoria,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT id,usuario_id,titulo,texto,categoria,creado FROM plantillas_observacion "
            "ORDER BY categoria COLLATE NOCASE, titulo COLLATE NOCASE, id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def crear_plantilla(usuario_id, titulo, texto, categoria=""):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO plantillas_observacion (usuario_id,titulo,texto,categoria,creado) VALUES (?,?,?,?,?)",
        (usuario_id, titulo, texto, categoria or "", _ahora_iso()),
    )
    conn.commit()
    pid = cur.lastrowid
    conn.close()
    return pid


def actualizar_plantilla(plantilla_id, **campos):
    """Actualiza titulo, texto y/o categoria. Devuelve True si existía la plantilla."""
    permitidos = {"titulo", "texto", "categoria"}
    sets, vals = [], []
    for k, v in campos.items():
        if k in permitidos:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        return False
    conn = get_conn()
    cur = conn.execute(f"UPDATE plantillas_observacion SET {', '.join(sets)} WHERE id=?",
                       (*vals, plantilla_id))
    conn.commit()
    ok = cur.rowcount > 0
    conn.close()
    return ok


def eliminar_plantilla(plantilla_id):
    conn = get_conn()
    cur = conn.execute("DELETE FROM plantillas_observacion WHERE id=?", (plantilla_id,))
    conn.commit()
    ok = cur.rowcount > 0
    conn.close()
    return ok


# ---------------------------------------------------------------- tokens de API

def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def crear_token(nombre, usuario_id):
    """Crea un token de API. Devuelve {"id", "token"}; el token en claro no se puede recuperar después."""
    token = "pc_" + secrets.token_urlsafe(32)
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO api_tokens (nombre,token_hash,usuario_id,activo,creado) VALUES (?,?,?,1,?)",
        (nombre, _hash_token(token), usuario_id, _ahora_iso()),
    )
    conn.commit()
    tid = cur.lastrowid
    conn.close()
    return {"id": tid, "token": token}


def usuario_de_token(token):
    """Usuario dueño de un token de API activo (sin campos de contraseña), o None.

    Registra `ultimo_uso`. Un token revocado o de un usuario inactivo no autentica.
    """
    if not token or not isinstance(token, str):
        return None
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT u.*, t.id AS _token_id FROM api_tokens t JOIN usuarios u ON u.id=t.usuario_id "
            "WHERE t.token_hash=? AND t.activo=1 AND u.activo=1", (_hash_token(token),)).fetchone()
        if not row:
            return None
        usuario = dict(row)
        conn.execute("UPDATE api_tokens SET ultimo_uso=? WHERE id=?", (_ahora_iso(), usuario.pop("_token_id")))
        conn.commit()
    finally:
        conn.close()
    usuario.pop("password_hash", None)
    usuario.pop("password_salt", None)
    return usuario


def listar_tokens():
    """Lista tokens sin el hash ni el token en claro."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT id,nombre,activo,creado,ultimo_uso FROM api_tokens ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def revocar_token(token_id):
    conn = get_conn()
    cur = conn.execute("UPDATE api_tokens SET activo=0 WHERE id=?", (token_id,))
    conn.commit()
    ok = cur.rowcount > 0
    conn.close()
    return ok


# ---------------------------------------------------------------- planificaciones

def _insertar_planificacion(conn, usuario_id, archivo_nombre, archivo_ruta, archivo_tipo, datos, estado):
    """Inserta el plan y su versión inicial en la transacción recibida."""
    ahora = time.time()
    # Columnas que SÍ seteamos (las demás usan DEFAULT o NULL)
    campos = {
        "usuario_id": usuario_id,
        "archivo_nombre": archivo_nombre,
        "archivo_ruta": str(archivo_ruta),
        "archivo_tipo": archivo_tipo,
        "asignatura": datos.get("asignatura"),
        "curso": datos.get("curso"),
        "docente_nombre": datos.get("docente_nombre"),
        "nombre_unidad": datos.get("nombre_unidad"),
        "fecha_inicio": datos.get("fecha_inicio"),
        "fecha_cierre": datos.get("fecha_cierre"),
        "cantidad_clases": datos.get("cantidad_clases"),
        "oa_basales": json.dumps(datos.get("oa_basales", []), ensure_ascii=False),
        "oat": json.dumps(datos.get("oat", []), ensure_ascii=False),
        "ruta": json.dumps(datos.get("ruta", []), ensure_ascii=False),
        "estrategias": json.dumps(datos.get("estrategias", []), ensure_ascii=False),
        "materiales": datos.get("materiales", ""),
        "evaluaciones": json.dumps(datos.get("evaluaciones", []), ensure_ascii=False),
        "estado": estado,
        "puntaje": None,
        "recomendacion": None,
        "analisis": None,
        "analizado_en": None,
        "mensaje_utp": None,
        "porcentaje_avance": 0.0,
        "filas_ejecutadas": json.dumps([], ensure_ascii=False),
        "avance_actualizado_en": None,
        "version": 1,
        "creado_en": ahora,
        "actualizado_en": ahora,
    }
    # Columnas que NO están en campos y no tienen DEFAULT en el schema:
    # estado_antes_ejecucion -> NULL
    # Las que tienen DEFAULT: porcentaje_avance, filas_ejecutadas, version ya las ponemos.
    placeholders = ", ".join(f":{k}" for k in campos.keys())
    columnas = ", ".join(campos.keys())
    sql = f"INSERT INTO planificaciones ({columnas}) VALUES ({placeholders})"
    cur = conn.execute(sql, campos)
    plan_id = cur.lastrowid
    conn.execute(
        "INSERT INTO versiones_plan (plan_id,version,evento,detalle,actor,creado_en) VALUES (?,?,?,?,?,?)",
        (plan_id, 1, "creada", f"Planificación recibida: {archivo_nombre}", "profesor", ahora),
    )
    return plan_id


def guardar_planificacion(usuario_id, archivo_nombre, archivo_ruta, archivo_tipo, datos, estado="enviada"):
    """Inserta una planificación usando placeholders nombrados para evitar desajuste de columnas."""
    conn = get_conn()
    try:
        plan_id = _insertar_planificacion(
            conn, usuario_id, archivo_nombre, archivo_ruta, archivo_tipo, datos, estado
        )
        conn.commit()
        return plan_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def huella_ya_importada(huella):
    conn = get_conn()
    try:
        row = conn.execute("SELECT 1 FROM correos_importados WHERE huella=?", (huella,)).fetchone()
        return row is not None
    finally:
        conn.close()


def guardar_planificacion_importada(usuario_id, archivo_nombre, archivo_ruta, archivo_tipo, datos, huella):
    """Reserva la huella y crea el plan en una sola transacción.

    Devuelve None si otra importación ya reservó el mismo adjunto. Así dos
    solicitudes concurrentes no pueden comprobar y registrar por separado.
    """
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            """INSERT INTO correos_importados (huella,plan_id,creado_en)
               VALUES (?,NULL,?) ON CONFLICT(huella) DO NOTHING""",
            (huella, time.time()),
        )
        if cur.rowcount == 0:
            conn.rollback()
            return None
        plan_id = _insertar_planificacion(
            conn, usuario_id, archivo_nombre, archivo_ruta, archivo_tipo, datos, "enviada"
        )
        conn.execute(
            "UPDATE correos_importados SET plan_id=? WHERE huella=?", (plan_id, huella)
        )
        conn.commit()
        return plan_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fila_a_dict(row):
    if not row:
        return None
    d = dict(row)
    for campo in ("oa_basales", "oat", "ruta", "estrategias", "evaluaciones", "filas_ejecutadas", "analisis"):
        if campo in d and isinstance(d[campo], str):
            try:
                d[campo] = json.loads(d[campo])
            except Exception:
                d[campo] = [] if campo != "analisis" else None
    return d


def obtener_plan(plan_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM planificaciones WHERE id=?", (plan_id,)).fetchone()
    conn.close()
    return fila_a_dict(row)


def listar_planificaciones(usuario_id=None, estado=None, asignatura=None, curso=None):
    conds, vals = [], []
    if usuario_id is not None:
        conds.append("p.usuario_id=?")
        vals.append(usuario_id)
    if estado:
        conds.append("p.estado=?")
        vals.append(estado)
    if asignatura:
        conds.append("p.asignatura LIKE ?")
        vals.append(f"%{asignatura}%")
    if curso:
        conds.append("p.curso LIKE ?")
        vals.append(f"%{curso}%")
    q = """SELECT p.*, u.nombre AS profesor_sistema, u.email AS profesor_email
           FROM planificaciones p JOIN usuarios u ON u.id=p.usuario_id"""
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY p.actualizado_en DESC"
    conn = get_conn()
    rows = conn.execute(q, vals).fetchall()
    conn.close()
    return [fila_a_dict(r) for r in rows]


def actualizar_plan(plan_id, **campos):
    permitidos = {
        "usuario_id", "asignatura", "curso", "docente_nombre", "nombre_unidad", "fecha_inicio", "fecha_cierre",
        "cantidad_clases", "oa_basales", "oat", "ruta", "estrategias", "materiales", "evaluaciones",
        "estado", "estado_antes_ejecucion", "puntaje", "recomendacion", "analisis", "analizado_en",
        "mensaje_utp", "porcentaje_avance", "filas_ejecutadas", "avance_actualizado_en", "version",
        "archivo_nombre", "archivo_ruta", "archivo_tipo",
    }
    for k in ("oa_basales", "oat", "ruta", "estrategias", "evaluaciones", "filas_ejecutadas", "analisis"):
        if k in campos and not isinstance(campos[k], str):
            campos[k] = json.dumps(campos[k], ensure_ascii=False)
    sets, vals = [], []
    for k, v in campos.items():
        if k in permitidos:
            sets.append(f"{k}=?")
            vals.append(v)
    sets.append("actualizado_en=?")
    vals.append(time.time())
    conn = get_conn()
    conn.execute(f"UPDATE planificaciones SET {', '.join(sets)} WHERE id=?", (*vals, plan_id))
    conn.commit()
    conn.close()


def nueva_version(plan_id, evento, detalle="", actor=""):
    conn = get_conn()
    row = conn.execute("SELECT COALESCE(MAX(version),0)+1 AS nv, actualizado_en FROM planificaciones WHERE id=?", (plan_id,)).fetchone()
    nv = row["nv"]
    conn.execute(
        "INSERT INTO versiones_plan (plan_id,version,evento,detalle,actor,creado_en) VALUES (?,?,?,?,?,?)",
        (plan_id, nv, evento, detalle, actor, time.time()),
    )
    conn.execute("UPDATE planificaciones SET version=? WHERE id=?", (nv, plan_id))
    conn.commit()
    conn.close()
    return nv


def historial_versiones(plan_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM versiones_plan WHERE plan_id=? ORDER BY id", (plan_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def registrar_evento(plan_id, evento, detalle="", actor=""):
    """Registra un evento en el historial sin crear una nueva versión del plan."""
    conn = get_conn()
    row = conn.execute("SELECT version FROM planificaciones WHERE id=?", (plan_id,)).fetchone()
    if row:
        conn.execute(
            "INSERT INTO versiones_plan (plan_id,version,evento,detalle,actor,creado_en) VALUES (?,?,?,?,?,?)",
            (plan_id, row["version"], evento, detalle, actor, time.time()),
        )
        conn.execute("UPDATE planificaciones SET actualizado_en=? WHERE id=?", (time.time(), plan_id))
        conn.commit()
    conn.close()


# ---------------------------------------------------------------- revisiones UTP

TIPOS_REVISION = ("presencial", "cuadernos", "libro_clases", "clases", "evaluaciones")


def obtener_revisiones(plan_id):
    out = {
        t: {"plan_id": plan_id, "tipo": t, "estado": "pendiente",
            "actualizado_en": None, "actualizado_por": None}
        for t in TIPOS_REVISION
    }
    conn = get_conn()
    rows = conn.execute("SELECT * FROM revisiones_plan WHERE plan_id=?", (plan_id,)).fetchall()
    conn.close()
    for r in rows:
        out[r["tipo"]] = dict(r)
    return out


def guardar_revision(plan_id, tipo, estado, actor=""):
    ahora = time.time()
    conn = get_conn()
    conn.execute(
        "INSERT INTO revisiones_plan (plan_id,tipo,estado,actualizado_en,actualizado_por) VALUES (?,?,?,?,?) "
        "ON CONFLICT(plan_id,tipo) DO UPDATE SET estado=excluded.estado, "
        "actualizado_en=excluded.actualizado_en, actualizado_por=excluded.actualizado_por",
        (plan_id, tipo, estado, ahora, actor),
    )
    conn.commit()
    conn.close()
    return obtener_revisiones(plan_id)


def eliminar_plan(plan_id):
    conn = get_conn()
    try:
        # Las revisiones se eliminan por ON DELETE CASCADE; las notificaciones
        # conservan su registro histórico, pero dejan de apuntar al plan.
        conn.execute("DELETE FROM versiones_plan WHERE plan_id=?", (plan_id,))
        conn.execute("DELETE FROM planificaciones WHERE id=?", (plan_id,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- notificaciones

def registrar_notificacion(plan_id, destino, asunto, cuerpo):
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO notificaciones (plan_id,destino,asunto,cuerpo,creado_en) VALUES (?,?,?,?,?)",
            (plan_id, destino, asunto, cuerpo, time.time()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def marcar_notificacion(nid, estado, detalle=""):
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE notificaciones SET estado=?, detalle=?, enviado_en=? WHERE id=?",
            (estado, detalle, time.time() if estado in ("enviada", "outbox") else None, nid),
        )
        conn.commit()
    finally:
        conn.close()


def listar_notificaciones(limite=100):
    conn = get_conn()
    rows = conn.execute(
        "SELECT n.*, p.nombre_unidad, p.asignatura, p.curso FROM notificaciones n "
        "LEFT JOIN planificaciones p ON p.id=n.plan_id ORDER BY n.id DESC LIMIT ?",
        (limite,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- calendarios de evaluación

def _id_evaluacion_calendario(asignatura, descripcion, usados):
    base = "cal-" + hashlib.sha1(
        f"{str(asignatura or '').strip().casefold()}\0{str(descripcion or '').strip().casefold()}".encode("utf-8")
    ).hexdigest()[:16]
    identificador = base
    sufijo = 2
    while identificador in usados:
        identificador = f"{base}-{sufijo}"
        sufijo += 1
    usados.add(identificador)
    return identificador


def guardar_calendario(usuario_id, mes, curso, archivo_nombre, archivo_ruta, huella, evaluaciones):
    """Crea o actualiza el calendario de un docente, mes y curso sin duplicarlo."""
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        anterior = conn.execute(
            "SELECT id FROM calendarios_evaluacion WHERE usuario_id=? AND mes=? AND curso=?",
            (usuario_id, mes, curso),
        ).fetchone()
        ahora = time.time()
        if anterior:
            calendario_id = anterior["id"]
            conn.execute(
                "UPDATE calendarios_evaluacion SET archivo_nombre=?,archivo_ruta=?,huella=?,actualizado_en=? WHERE id=?",
                (archivo_nombre, str(archivo_ruta), huella, ahora, calendario_id),
            )
        else:
            cur = conn.execute(
                """INSERT INTO calendarios_evaluacion
                   (usuario_id,mes,curso,archivo_nombre,archivo_ruta,huella,creado_en,actualizado_en)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (usuario_id, mes, curso, archivo_nombre, str(archivo_ruta), huella, ahora, ahora),
            )
            calendario_id = cur.lastrowid

        controles_anteriores = {
            fila["evaluacion_id"]: bool(fila["realizada"])
            for fila in conn.execute(
                "SELECT evaluacion_id,realizada FROM evaluaciones_calendario WHERE calendario_id=?",
                (calendario_id,),
            ).fetchall()
        }
        conn.execute("DELETE FROM evaluaciones_calendario WHERE calendario_id=?", (calendario_id,))
        usados = set()
        for evaluacion in evaluaciones or []:
            identificador = _id_evaluacion_calendario(
                evaluacion.get("asignatura"), evaluacion.get("descripcion"), usados
            )
            conn.execute(
                """INSERT INTO evaluaciones_calendario
                   (calendario_id,evaluacion_id,fecha,asignatura,descripcion,realizada)
                   VALUES (?,?,?,?,?,?)""",
                (
                    calendario_id, identificador, evaluacion["fecha"], evaluacion["asignatura"],
                    evaluacion.get("descripcion") or "", int(controles_anteriores.get(identificador, False)),
                ),
            )
        conn.commit()
        return {
            "id": calendario_id,
            "actualizada": bool(anterior),
            "calendario": obtener_calendario(calendario_id),
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def obtener_calendario(calendario_id, usuario_id=None):
    conn = get_conn()
    cond = "c.id=?"
    valores = [calendario_id]
    if usuario_id is not None:
        cond += " AND c.usuario_id=?"
        valores.append(usuario_id)
    row = conn.execute(
        f"""SELECT c.*,u.nombre AS docente,u.email AS docente_email
            FROM calendarios_evaluacion c JOIN usuarios u ON u.id=c.usuario_id WHERE {cond}""",
        valores,
    ).fetchone()
    if not row:
        conn.close()
        return None
    calendario = dict(row)
    calendario["evaluaciones"] = [
        {
            "evaluacion_id": fila["evaluacion_id"], "fecha": fila["fecha"],
            "asignatura": fila["asignatura"], "descripcion": fila["descripcion"],
            "realizada": bool(fila["realizada"]),
        }
        for fila in conn.execute(
            "SELECT * FROM evaluaciones_calendario WHERE calendario_id=? ORDER BY fecha,evaluacion_id",
            (calendario_id,),
        ).fetchall()
    ]
    conn.close()
    return calendario


def listar_calendarios(usuario_id=None):
    conn = get_conn()
    sql = "SELECT id FROM calendarios_evaluacion"
    valores = ()
    if usuario_id is not None:
        sql += " WHERE usuario_id=?"
        valores = (usuario_id,)
    sql += " ORDER BY mes DESC,id DESC"
    ids = [fila["id"] for fila in conn.execute(sql, valores).fetchall()]
    conn.close()
    return [obtener_calendario(calendario_id) for calendario_id in ids]


def listar_evaluaciones_calendario(usuario_id=None):
    conn = get_conn()
    sql = """SELECT c.id AS calendario_id,c.mes,c.curso,c.archivo_nombre,
                    u.nombre AS docente,e.evaluacion_id,e.fecha,e.asignatura,e.descripcion,e.realizada
             FROM calendarios_evaluacion c
             JOIN usuarios u ON u.id=c.usuario_id
             JOIN evaluaciones_calendario e ON e.calendario_id=c.id"""
    valores = ()
    if usuario_id is not None:
        sql += " WHERE c.usuario_id=?"
        valores = (usuario_id,)
    sql += " ORDER BY e.fecha,e.asignatura,e.evaluacion_id"
    filas = conn.execute(sql, valores).fetchall()
    conn.close()
    return [dict(fila) for fila in filas]


def actualizar_evaluacion_calendario(calendario_id, evaluacion_id, fecha, realizada):
    conn = get_conn()
    try:
        cur = conn.execute(
            "UPDATE evaluaciones_calendario SET fecha=?,realizada=? WHERE calendario_id=? AND evaluacion_id=?",
            (fecha, int(realizada), calendario_id, evaluacion_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def reservar_alerta_calendario(clave, calendario_id, evaluacion_id, fecha, dias_restantes):
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO alertas_calendario "
            "(clave,calendario_id,evaluacion_id,fecha,dias_restantes,creado_en) VALUES (?,?,?,?,?,?)",
            (clave, calendario_id, evaluacion_id, fecha, dias_restantes, time.time()),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def liberar_alerta_calendario(clave):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM alertas_calendario WHERE clave=?", (clave,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- alertas de evaluación

def reservar_alerta_evaluacion(clave, plan_id, evaluacion_id, fecha, dias_restantes):
    """Reserva una alerta de forma atómica para evitar envíos duplicados."""
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO alertas_evaluacion "
            "(clave,plan_id,evaluacion_id,fecha,dias_restantes,creado_en) VALUES (?,?,?,?,?,?)",
            (clave, plan_id, evaluacion_id, fecha, dias_restantes, time.time()),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def liberar_alerta_evaluacion(clave):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM alertas_evaluacion WHERE clave=?", (clave,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- plan anual

def _clave_texto(texto):
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9ñ]+", " ", t).split())


def _fila_plan_anual(row):
    if not row:
        return None
    d = dict(row)
    for campo in ("datos", "diagnostico"):
        if isinstance(d.get(campo), str):
            try:
                d[campo] = json.loads(d[campo])
            except Exception:
                d[campo] = {}
    return d


def guardar_plan_anual(usuario_id, archivo_nombre, archivo_ruta, archivo_tipo, huella, datos):
    """Inserta o actualiza el plan anual de una asignatura y cursos.

    Si ya existe un plan del mismo año, asignatura y cursos, se reemplaza en el
    mismo registro (no se duplica) y se conserva el archivo anterior solo si el
    llamador lo decide. Devuelve {"id", "actualizado"}.
    """
    datos = datos or {}
    anio = datos.get("anio")
    asignatura = datos.get("asignatura") or "Sin asignatura"
    cursos = ", ".join(datos.get("cursos") or []) or "Sin curso"
    diagnostico = datos.get("diagnostico") or {}
    ahora = time.time()

    conn = get_conn()
    try:
        existente = None
        for row in conn.execute("SELECT id, anio, asignatura, cursos, archivo_ruta FROM planes_anuales"):
            if (row["anio"] == anio
                    and _clave_texto(row["asignatura"]) == _clave_texto(asignatura)
                    and _clave_texto(row["cursos"]) == _clave_texto(cursos)):
                existente = row
                break
        payload = (
            usuario_id, anio, asignatura, cursos, archivo_nombre, str(archivo_ruta),
            archivo_tipo, huella, json.dumps(datos, ensure_ascii=False),
            json.dumps(diagnostico, ensure_ascii=False), ahora,
        )
        if existente:
            conn.execute(
                """UPDATE planes_anuales SET usuario_id=?, anio=?, asignatura=?, cursos=?,
                   archivo_nombre=?, archivo_ruta=?, archivo_tipo=?, huella=?, datos=?,
                   diagnostico=?, actualizado_en=? WHERE id=?""",
                (*payload, existente["id"]),
            )
            plan_id, actualizado = existente["id"], True
        else:
            cur = conn.execute(
                """INSERT INTO planes_anuales
                   (usuario_id, anio, asignatura, cursos, archivo_nombre, archivo_ruta,
                    archivo_tipo, huella, datos, diagnostico, creado_en, actualizado_en)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (*payload, ahora),
            )
            plan_id, actualizado = cur.lastrowid, False
        conn.commit()
        return {
            "id": plan_id,
            "actualizado": actualizado,
            "archivo_anterior": existente["archivo_ruta"] if existente else None,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def listar_planes_anuales():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM planes_anuales ORDER BY actualizado_en DESC").fetchall()
    conn.close()
    return [_fila_plan_anual(r) for r in rows]


def obtener_plan_anual(plan_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM planes_anuales WHERE id=?", (plan_id,)).fetchone()
    conn.close()
    return _fila_plan_anual(row)


def eliminar_plan_anual(plan_id):
    conn = get_conn()
    conn.execute("DELETE FROM planes_anuales WHERE id=?", (plan_id,))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- utilidades

def plan_archivo_guardar(nombre_original, contenido: bytes):
    safe = "".join(c for c in nombre_original if c.isalnum() or c in " .-_()áéíóúÁÉÍÓÚñÑ").strip() or "plan.docx"
    stamp = str(time.time_ns())
    dest = ARCHIVOS_DIR / f"{stamp}_{safe}"
    dest.write_bytes(contenido)
    return dest


def stats_panel():
    conn = get_conn()
    out = {}
    for est in ("enviada", "en_analisis", "observada", "aprobada", "en_ejecucion", "cerrada"):
        row = conn.execute("SELECT COUNT(*) AS c FROM planificaciones WHERE estado=?", (est,)).fetchone()
        out[est] = row["c"]
    row = conn.execute("SELECT COUNT(*) AS c FROM usuarios WHERE rol='profesor' AND activo=1").fetchone()
    out["profesores"] = row["c"]
    row = conn.execute("SELECT AVG(puntaje) AS m FROM planificaciones WHERE puntaje IS NOT NULL").fetchone()
    out["puntaje_promedio"] = round(row["m"], 1) if row["m"] is not None else None
    row = conn.execute("SELECT AVG(porcentaje_avance) AS m FROM planificaciones WHERE estado IN ('aprobada','en_ejecucion','cerrada')").fetchone()
    out["avance_promedio"] = round(row["m"], 1) if row["m"] is not None else 0.0
    conn.close()
    return out
