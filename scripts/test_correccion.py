# -*- coding: utf-8 -*-
"""Prueba aislada: una corrección actualiza la planificación original.

Usa una copia temporal de app/ y una base SQLite temporal. Los envíos de correo
se sustituyen para que la prueba nunca use la configuración ni los datos reales.
"""
import http.client
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
ARCHIVO = ROOT / "Documentos" / "Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx"
ARCHIVO_SIN_CURSO = ROOT / "Documentos" / "Planificacion_por_unidad_CIENCIAS_NATURALES_4_Basico.docx"
if not ARCHIVO.is_file():
    ARCHIVO = ROOT / "Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx"
if not ARCHIVO_SIN_CURSO.is_file():
    ARCHIVO_SIN_CURSO = ROOT / "Planificacion_por_unidad_CIENCIAS_NATURALES_4_Basico.docx"


class CorreccionPlanificacionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="plancurric-test-", ignore_cleanup_errors=True)
        cls.workspace = Path(cls.temp.name)
        shutil.copytree(ROOT / "app", cls.workspace / "app", ignore=shutil.ignore_patterns("__pycache__"))
        _real = str(ROOT / "app")
        for _n in ("db", "emails", "server", "analyzer", "cronograma", "alertas",
                   "parser_docx", "parser_calendario", "parser_plan_anual"):
            sys.modules.pop(_n, None)
        sys.path[:] = [p for p in sys.path if p != _real]
        sys.path.insert(0, str(cls.workspace / "app"))

        import db
        import server

        if not str(db.DB_PATH).startswith(str(cls.temp.name)):
            raise RuntimeError("La prueba intentó usar la base de datos real")

        cls.db = db
        cls.server = server
        cls.teacher = db.crear_usuario(
            "Docente de prueba", "docente@example.cl", "profesor", "clave-temporal", usuario="docente"
        )
        cls.utp = db.crear_usuario(
            "UTP de prueba", "utp@example.cl", "utp", "clave-temporal", usuario="utp"
        )
        cls.email_patch = mock.patch.object(server.emails, "enviar", return_value=("outbox", "prueba aislada"))
        cls.email_patch.start()
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        cls.email_patch.stop()
        sys.path.remove(str(cls.workspace / "app"))
        cls.temp.cleanup()

    def setUp(self):
        conn = self.db.get_conn()
        try:
            conn.execute("DELETE FROM planificaciones")
            conn.commit()
        finally:
            conn.close()

    def request(self, method, path, body=None, headers=None, token=None):
        headers = dict(headers or {})
        if token:
            headers["Cookie"] = f"sesion={token}"
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
                try:
                    data = json.loads(raw or b"{}")
                except json.JSONDecodeError:
                    data = {"raw": raw.decode("utf-8", "replace")}
                return exc.code, data
            finally:
                exc.close()

    def login(self, username):
        status, _ = self.request(
            "POST", "/api/login",
            json.dumps({"usuario": username, "password": "clave-temporal"}).encode(),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=30)
        conn.request(
            "POST", "/api/login",
            json.dumps({"usuario": username, "password": "clave-temporal"}),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        response.read()
        cookie = response.getheader("Set-Cookie")
        conn.close()
        self.assertIsNotNone(cookie)
        return cookie.split(";", 1)[0].split("=", 1)[1]

    def multipart(self, filename, content):
        boundary = "----" + uuid.uuid4().hex
        out = io.BytesIO()
        out.write(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="archivo"; '
                f'filename="{filename}"\r\n'
                "Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n"
            ).encode()
        )
        out.write(content)
        out.write(f"\r\n--{boundary}--\r\n".encode())
        return out.getvalue(), {"Content-Type": f"multipart/form-data; boundary={boundary}"}

    def test_reenvio_corrige_el_mismo_registro_sin_duplicarlo(self):
        teacher_token = self.login("docente")
        utp_token = self.login("utp")
        original_content = ARCHIVO.read_bytes()
        body, headers = self.multipart("planificacion-original.docx", original_content)
        status, created = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, created)
        original_id = created["id"]
        self.assertEqual(created["planificacion"]["version"], 1)

        status, observed = self.request(
            "POST", f"/api/planificaciones/{original_id}/decidir",
            json.dumps({"accion": "observar", "mensaje": "Corregir la planificación"}).encode(),
            {"Content-Type": "application/json"}, utp_token,
        )
        self.assertEqual(status, 200, observed)
        self.assertEqual(observed["estado"], "observada")

        body, headers = self.multipart("planificacion-corregida-v2.docx", original_content)
        status, corrected = self.request(
            "POST", f"/api/planificaciones/{original_id}/version", body, headers, teacher_token
        )
        self.assertEqual(status, 200, corrected)
        self.assertEqual(corrected["id"], original_id, "La corrección creó una planificación nueva")
        self.assertEqual(corrected["planificacion"]["id"], original_id)
        self.assertEqual(corrected["planificacion"]["estado"], "enviada")
        self.assertEqual(corrected["planificacion"]["version"], 3)
        self.assertEqual(corrected["planificacion"]["archivo_nombre"], "planificacion-corregida-v2.docx")
        self.assertEqual(corrected["planificacion"]["mensaje_utp"], "")

        status, listed = self.request("GET", "/api/planificaciones", token=utp_token)
        self.assertEqual(status, 200)
        self.assertEqual([p["id"] for p in listed["planificaciones"]], [original_id])

        status, detail = self.request("GET", f"/api/planificaciones/{original_id}", token=teacher_token)
        self.assertEqual(status, 200)
        history = detail["planificacion"]["historial"]
        self.assertEqual([event["evento"] for event in history], ["creada", "observada", "nueva_version"])
        self.assertEqual([event["version"] for event in history], [1, 2, 3])

        status, approved = self.request(
            "POST", f"/api/planificaciones/{original_id}/decidir",
            json.dumps({"accion": "aprobar", "mensaje": "Corrección aprobada"}).encode(),
            {"Content-Type": "application/json"}, utp_token,
        )
        self.assertEqual(status, 200, approved)
        self.assertEqual(approved["estado"], "aprobada")
        self.assertEqual(self.db.stats_panel()["aprobada"], 1)
        self.assertEqual(self.db.stats_panel()["enviada"], 0)

        # UTP también puede subir la corrección recibida, sin indicar docente.
        status, observed_again = self.request(
            "POST", f"/api/planificaciones/{original_id}/decidir",
            json.dumps({"accion": "observar", "mensaje": "Precisar objetivos y evaluaciones"}).encode(),
            {"Content-Type": "application/json"}, utp_token,
        )
        self.assertEqual(status, 200, observed_again)
        body, headers = self.multipart("ciencias-corregida-sin-curso.docx", ARCHIVO_SIN_CURSO.read_bytes())
        status, corrected_by_utp = self.request(
            "POST", f"/api/planificaciones/{original_id}/version", body, headers, utp_token
        )
        self.assertEqual(status, 200, corrected_by_utp)
        self.assertEqual(corrected_by_utp["id"], original_id)
        self.assertEqual(corrected_by_utp["planificacion"]["version"], 6)
        self.assertEqual(corrected_by_utp["planificacion"]["usuario_id"], self.teacher)
        self.assertEqual(corrected_by_utp["planificacion"]["curso"], "")
        self.assertEqual(corrected_by_utp["planificacion"]["docente_nombre"], "Isabel Castillo")
        self.assertEqual(len(corrected_by_utp["planificacion"]["evaluaciones"]), 6)

        status, listed = self.request("GET", "/api/planificaciones", token=utp_token)
        self.assertEqual(status, 200)
        self.assertEqual([p["id"] for p in listed["planificaciones"]], [original_id])
        status, detail = self.request("GET", f"/api/planificaciones/{original_id}", token=utp_token)
        self.assertEqual(status, 200)
        ultimo_evento = detail["planificacion"]["historial"][-1]
        self.assertIn(
            f"97 → {corrected_by_utp['analisis']['puntaje']}/100",
            ultimo_evento["detalle"],
            "El historial debe mostrar la comparación del análisis anterior y el nuevo",
        )

        # El borrado es exclusivo de UTP y elimina el registro y su archivo actual.
        archivo_actual = Path(corrected_by_utp["planificacion"]["archivo_ruta"])
        self.assertTrue(archivo_actual.exists())
        status, _ = self.request(
            "POST", f"/api/planificaciones/{original_id}/eliminar",
            b"{}", {"Content-Type": "application/json"}, teacher_token,
        )
        self.assertEqual(status, 403, "Un docente no debe borrar planificaciones")
        self.assertIsNotNone(self.db.obtener_plan(original_id))

        status, deleted = self.request(
            "POST", f"/api/planificaciones/{original_id}/eliminar",
            b"{}", {"Content-Type": "application/json"}, utp_token,
        )
        self.assertEqual(status, 200, deleted)
        self.assertIsNone(self.db.obtener_plan(original_id))
        self.assertFalse(archivo_actual.exists(), "Debe eliminarse el archivo de la planificación borrada")
        status, _ = self.request("GET", f"/api/planificaciones/{original_id}", token=utp_token)
        self.assertEqual(status, 404)
        status, listed = self.request("GET", "/api/planificaciones", token=utp_token)
        self.assertEqual(status, 200)
        self.assertEqual(listed["planificaciones"], [])

        conn = self.db.get_conn()
        try:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM versiones_plan WHERE plan_id=?", (original_id,)
            ).fetchone()[0], 0)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM revisiones_plan WHERE plan_id=?", (original_id,)
            ).fetchone()[0], 0)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM notificaciones WHERE plan_id=?", (original_id,)
            ).fetchone()[0], 0)
            self.assertGreater(conn.execute(
                "SELECT COUNT(*) FROM notificaciones WHERE plan_id IS NULL AND asunto LIKE 'PlanCurric:%'"
            ).fetchone()[0], 0, "Las notificaciones deben conservarse sin referencia al plan borrado")
        finally:
            conn.close()
    def test_flujo_general_actualiza_la_planificacion_observada_sin_duplicarla(self):
        teacher_token = self.login("docente")
        utp_token = self.login("utp")
        body, headers = self.multipart("planificacion-general-original.docx", ARCHIVO.read_bytes())
        status, created = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, created)
        original_id = created["id"]

        status, _ = self.request(
            "POST", f"/api/planificaciones/{original_id}/decidir",
            json.dumps({"accion": "observar", "mensaje": "Corregir la planificación"}).encode(),
            {"Content-Type": "application/json"}, utp_token,
        )
        self.assertEqual(status, 200)

        body, headers = self.multipart("planificacion-general-corregida.docx", ARCHIVO.read_bytes())
        status, corrected = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, corrected)
        self.assertEqual(corrected["id"], original_id, "La carga general duplicó la planificación observada")
        self.assertEqual(corrected["planificacion"]["estado"], "enviada")
        self.assertEqual(corrected["planificacion"]["version"], 3)

        status, listed = self.request("GET", "/api/planificaciones", token=utp_token)
        self.assertEqual(status, 200)
        coincidencias = [p for p in listed["planificaciones"] if p["id"] == original_id]
        self.assertEqual(len(coincidencias), 1)
        self.assertEqual(
            len([p for p in listed["planificaciones"] if p["nombre_unidad"] == created["planificacion"]["nombre_unidad"]]),
            1,
            "Debe existir una sola planificación para la misma unidad",
        )
    def test_utp_puede_actualizar_sin_docente_ni_curso_en_el_archivo(self):
        from docx import Document

        teacher_token = self.login("docente")
        utp_token = self.login("utp")
        body, headers = self.multipart("sin-metadatos-original.docx", ARCHIVO.read_bytes())
        status, created = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, created)
        original_id = created["id"]

        status, _ = self.request(
            "POST", f"/api/planificaciones/{original_id}/decidir",
            json.dumps({"accion": "observar", "mensaje": "Corregir sin docente ni curso"}).encode(),
            {"Content-Type": "application/json"}, utp_token,
        )
        self.assertEqual(status, 200)

        documento = Document(str(ARCHIVO))
        vistas = set()
        for tabla in documento.tables:
            for fila in tabla.rows:
                for celda in fila.cells:
                    if celda._tc in vistas:
                        continue
                    vistas.add(celda._tc)
                    if celda.text.strip() == "Pedro Perez":
                        celda.text = ""
                    elif celda.text.strip().startswith("LENGUA Y LITERATURA"):
                        celda.text = "LENGUA Y LITERATURA"
        salida = self.workspace / "sin-docente-ni-curso.docx"
        documento.save(str(salida))

        body, headers = self.multipart("sin-docente-ni-curso.docx", salida.read_bytes())
        status, corrected = self.request(
            "POST", "/api/planificaciones", body, headers, utp_token
        )
        self.assertEqual(status, 200, corrected)
        self.assertEqual(corrected["id"], original_id)
        self.assertTrue(corrected["actualizada"])
        self.assertEqual(corrected["planificacion"]["usuario_id"], self.teacher)
        self.assertEqual(corrected["planificacion"]["curso"], "")
        self.assertEqual(corrected["planificacion"]["docente_nombre"], "Docente de prueba")
        self.assertEqual(corrected["planificacion"]["version"], 3)

        status, listed = self.request("GET", "/api/planificaciones", token=utp_token)
        self.assertEqual(status, 200)
        self.assertEqual(
            len([p for p in listed["planificaciones"] if p["nombre_unidad"] == "UNIDAD 4"]),
            1,
        )
    def test_carga_inicial_prepara_controles_de_evaluacion(self):
        teacher_token = self.login("docente")
        body, headers = self.multipart("planificacion-con-evaluaciones.docx", ARCHIVO.read_bytes())
        status, created = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, created)
        evaluaciones = created["planificacion"]["evaluaciones"]
        self.assertGreater(len(evaluaciones), 0)
        for evaluacion in evaluaciones:
            self.assertTrue(evaluacion.get("id"), "Cada evaluación necesita un identificador estable")
            self.assertIn("fecha", evaluacion)
            self.assertIn("fecha_sugerida", evaluacion)
            self.assertFalse(evaluacion["realizada"])

    def test_importacion_desde_casilla_prepara_controles_de_evaluacion(self):
        utp_token = self.login("utp")
        correos = [{
            "remitente": "docente@example.cl",
            "asunto": "Planificación de unidad",
            "adjuntos": [{"nombre": "planificacion-desde-casilla.docx", "contenido": ARCHIVO.read_bytes()}],
        }]
        with mock.patch.object(self.server.emails, "revisar_bandeja", return_value=correos):
            status, response = self.request("POST", "/api/bandeja", b"{}", {"Content-Type": "application/json"}, utp_token)
        self.assertEqual(status, 200, response)
        self.assertEqual(len(response["importadas"]), 1)
        plan = self.db.obtener_plan(response["importadas"][0]["plan_id"])
        self.assertTrue(plan["evaluaciones"][0].get("id"))
        self.assertIn("fecha", plan["evaluaciones"][0])
        self.assertIn("fecha_sugerida", plan["evaluaciones"][0])

    def test_correccion_conserva_fecha_y_estado_de_evaluaciones_iguales(self):
        teacher_token = self.login("docente")
        utp_token = self.login("utp")
        body, headers = self.multipart("planificacion-original.docx", ARCHIVO.read_bytes())
        status, created = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, created)
        original_id = created["id"]
        evaluaciones = created["planificacion"]["evaluaciones"]
        evaluaciones[0]["fecha"] = "2026-11-12"
        evaluaciones[0]["realizada"] = True
        self.db.actualizar_plan(original_id, evaluaciones=evaluaciones)

        status, _ = self.request(
            "POST", f"/api/planificaciones/{original_id}/decidir",
            json.dumps({"accion": "observar", "mensaje": "Corregir sin alterar las evaluaciones"}).encode(),
            {"Content-Type": "application/json"}, utp_token,
        )
        self.assertEqual(status, 200)

        body, headers = self.multipart("planificacion-corregida.docx", ARCHIVO.read_bytes())
        status, corrected = self.request(
            "POST", f"/api/planificaciones/{original_id}/version", body, headers, teacher_token
        )
        self.assertEqual(status, 200, corrected)
        self.assertEqual(corrected["id"], original_id)
        primera = corrected["planificacion"]["evaluaciones"][0]
        self.assertEqual(primera["fecha"], "2026-11-12")
        self.assertTrue(primera["realizada"])

    def test_carga_general_conserva_fecha_y_estado_de_evaluaciones_iguales(self):
        teacher_token = self.login("docente")
        utp_token = self.login("utp")
        body, headers = self.multipart("planificacion-original.docx", ARCHIVO.read_bytes())
        status, created = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, created)
        original_id = created["id"]
        evaluaciones = created["planificacion"]["evaluaciones"]
        evaluaciones[0]["fecha"] = "2026-11-12"
        self.db.actualizar_plan(original_id, evaluaciones=evaluaciones)
        status, _ = self.request(
            "POST", f"/api/planificaciones/{original_id}/decidir",
            json.dumps({"accion": "observar", "mensaje": "Corregir la planificación"}).encode(),
            {"Content-Type": "application/json"}, utp_token,
        )
        self.assertEqual(status, 200)

        body, headers = self.multipart("planificacion-corregida.docx", ARCHIVO.read_bytes())
        status, corrected = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, corrected)
        self.assertEqual(corrected["id"], original_id)
        self.assertEqual(corrected["planificacion"]["evaluaciones"][0]["fecha"], "2026-11-12")

    def test_cronograma_utp_ve_todo_y_docente_solo_lo_propio(self):
        self.db.crear_usuario(
            "Segundo docente", "segundo@example.cl", "profesor", "clave-temporal", usuario="segundo"
        )
        for token, archivo in ((self.login("docente"), ARCHIVO), (self.login("segundo"), ARCHIVO_SIN_CURSO)):
            body, headers = self.multipart("planificacion.docx", archivo.read_bytes())
            status, _ = self.request("POST", "/api/planificaciones", body, headers, token)
            self.assertEqual(status, 200)

        status, cronograma_utp = self.request("GET", "/api/cronograma", token=self.login("utp"))
        self.assertEqual(status, 200, cronograma_utp)
        self.assertEqual(len(cronograma_utp["evaluaciones"]), 9)
        self.assertIn("7° Y 8° BÁSICO", cronograma_utp["cursos"])
        self.assertIn("CIENCIAS NATURALES 4° BÁSICO", cronograma_utp["asignaturas"])

        status, cronograma_docente = self.request("GET", "/api/cronograma", token=self.login("docente"))
        self.assertEqual(status, 200, cronograma_docente)
        self.assertEqual(len(cronograma_docente["evaluaciones"]), 3)
        self.assertEqual({item["plan_id"] for item in cronograma_docente["evaluaciones"]}, {
            item["plan_id"] for item in cronograma_utp["evaluaciones"]
            if item["docente"] == "Docente de prueba"
        })

        query = urllib.parse.urlencode({"asignatura": "CIENCIAS NATURALES 4° BÁSICO"})
        status, filtrado = self.request("GET", f"/api/cronograma?{query}", token=self.login("utp"))
        self.assertEqual(status, 200, filtrado)
        self.assertEqual(len(filtrado["evaluaciones"]), 6)
        self.assertTrue(all(item["asignatura"] == "CIENCIAS NATURALES 4° BÁSICO" for item in filtrado["evaluaciones"]))

    def test_docente_puede_confirmar_fecha_y_estado_de_su_evaluacion(self):
        teacher_token = self.login("docente")
        body, headers = self.multipart("planificacion.docx", ARCHIVO.read_bytes())
        status, created = self.request("POST", "/api/planificaciones", body, headers, teacher_token)
        self.assertEqual(status, 200, created)
        plan_id = created["id"]
        status, cronograma = self.request("GET", "/api/cronograma", token=teacher_token)
        self.assertEqual(status, 200, cronograma)
        evaluacion_id = cronograma["evaluaciones"][0]["evaluacion_id"]

        cuerpo = {"evaluacion_id": evaluacion_id, "fecha": "12/11/2026", "realizada": True}
        status, actualizada = self.request(
            "POST", f"/api/planificaciones/{plan_id}/evaluacion",
            json.dumps(cuerpo).encode(), {"Content-Type": "application/json"}, teacher_token,
        )
        self.assertEqual(status, 200, actualizada)
        evaluacion = actualizada["evaluacion"]
        self.assertEqual(evaluacion["fecha"], "2026-11-12")
        self.assertTrue(evaluacion["realizada"])

        status, invalida = self.request(
            "POST", f"/api/planificaciones/{plan_id}/evaluacion",
            json.dumps({"evaluacion_id": evaluacion_id, "fecha": "31/02/2026", "realizada": False}).encode(),
            {"Content-Type": "application/json"}, teacher_token,
        )
        self.assertEqual(status, 400, invalida)
        plan = self.db.obtener_plan(plan_id)
        guardada = next(item for item in plan["evaluaciones"] if item["id"] == evaluacion_id)
        self.assertEqual(guardada["fecha"], "2026-11-12")
        self.assertTrue(guardada["realizada"])
        self.assertEqual(plan["version"], 1)
        self.assertEqual(self.db.historial_versiones(plan_id)[-1]["evento"], "evaluacion")

    def test_solo_utp_o_dueno_puede_editar_una_evaluacion(self):
        self.db.crear_usuario(
            "Segundo docente", "segundo@example.cl", "profesor", "clave-temporal", usuario="segundo"
        )
        teacher_token = self.login("docente")
        other_token = self.login("segundo")
        body, headers = self.multipart("planificacion.docx", ARCHIVO.read_bytes())
        status, created = self.request("POST", "/api/planificaciones", body, headers, teacher_token)
        self.assertEqual(status, 200, created)
        plan_id = created["id"]
        status, cronograma = self.request("GET", "/api/cronograma", token=teacher_token)
        self.assertEqual(status, 200, cronograma)
        evaluacion_id = cronograma["evaluaciones"][0]["evaluacion_id"]
        cuerpo = json.dumps({"evaluacion_id": evaluacion_id, "fecha": "2026-11-12", "realizada": False}).encode()

        status, _ = self.request(
            "POST", f"/api/planificaciones/{plan_id}/evaluacion", cuerpo,
            {"Content-Type": "application/json"}, other_token,
        )
        self.assertEqual(status, 403)
        status, utp = self.request(
            "POST", f"/api/planificaciones/{plan_id}/evaluacion", cuerpo,
            {"Content-Type": "application/json"}, self.login("utp"),
        )
        self.assertEqual(status, 200, utp)
        status, desconocida = self.request(
            "POST", f"/api/planificaciones/{plan_id}/evaluacion",
            json.dumps({"evaluacion_id": "no-existe", "fecha": "2026-11-12"}).encode(),
            {"Content-Type": "application/json"}, self.login("utp"),
        )
        self.assertEqual(status, 404, desconocida)

    def test_abrir_panel_utp_revisa_alertas_proximas(self):
        teacher_token = self.login("docente")
        body, headers = self.multipart("planificacion.docx", ARCHIVO.read_bytes())
        status, created = self.request("POST", "/api/planificaciones", body, headers, teacher_token)
        self.assertEqual(status, 200, created)
        plan = created["planificacion"]
        plan["evaluaciones"][0]["fecha"] = (date.today() + timedelta(days=3)).isoformat()
        self.db.actualizar_plan(plan["id"], evaluaciones=plan["evaluaciones"])

        status, panel = self.request("GET", "/api/panel", token=self.login("utp"))
        self.assertEqual(status, 200, panel)
        self.assertEqual((panel.get("alertas") or {}).get("alertas"), 1)
        notas = [
            item for item in self.db.listar_notificaciones(100)
            if item["asunto"].startswith("PlanCurric: evaluación")
        ]
        self.assertEqual(len(notas), 1)

    def test_coincidencias_ambiguas_no_crean_otro_registro(self):
        teacher_token = self.login("docente")
        utp_token = self.login("utp")
        self.db.crear_usuario(
            "Segundo docente", "segundo@example.cl", "profesor", "clave-temporal", usuario="segundo"
        )
        for token in (teacher_token, self.login("segundo")):
            body, headers = self.multipart("misma-unidad.docx", ARCHIVO.read_bytes())
            status, _ = self.request("POST", "/api/planificaciones", body, headers, token)
            self.assertEqual(status, 200)

        body, headers = self.multipart("misma-unidad-corregida.docx", ARCHIVO.read_bytes())
        status, response = self.request(
            "POST", "/api/planificaciones", body, headers, utp_token
        )
        self.assertEqual(status, 409, response)
        self.assertIn("más de una planificación", response["error"])

        status, listed = self.request("GET", "/api/planificaciones", token=utp_token)
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["planificaciones"]), 2)

    def test_unidad_distinta_se_crea_como_planificacion_nueva(self):
        teacher_token = self.login("docente")
        body, headers = self.multipart("lengua.docx", ARCHIVO.read_bytes())
        status, first = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, first)

        body, headers = self.multipart("ciencias.docx", ARCHIVO_SIN_CURSO.read_bytes())
        status, second = self.request(
            "POST", "/api/planificaciones", body, headers, teacher_token
        )
        self.assertEqual(status, 200, second)
        self.assertNotEqual(second["id"], first["id"])
        self.assertFalse(second["actualizada"])
        self.assertEqual(second["planificacion"]["version"], 1)

        status, listed = self.request("GET", "/api/planificaciones", token=teacher_token)
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["planificaciones"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
