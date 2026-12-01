# -*- coding: utf-8 -*-
"""Pruebas aisladas de los parches de seguridad y recuperación de PlanCurric."""
import http.client
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
ARCHIVO = ROOT / "Documentos" / "Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx"
if not ARCHIVO.is_file():
    ARCHIVO = ROOT / "Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx"


class ParchesPlanCurricTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="plancurric-parches-", ignore_cleanup_errors=True)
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

        cls.db = db
        cls.server = server
        if not str(db.DB_PATH).startswith(str(cls.temp.name)):
            raise RuntimeError("La prueba intentó usar la base de datos real")
        cls.teacher = db.crear_usuario(
            "Docente de prueba", "docente@example.cl", "profesor", "clave-temporal", usuario="docente"
        )
        cls.other_teacher = db.crear_usuario(
            "Otro docente", "otro@example.cl", "profesor", "clave-temporal", usuario="otro"
        )
        cls.utp = db.crear_usuario(
            "UTP de prueba", "utp@example.cl", "utp", "clave-temporal", usuario="utp"
        )
        cls.email_patch = mock.patch.object(server.emails, "enviar", return_value=("outbox", "prueba aislada"))
        cls.email_patch.start()

        class SilentHandler(server.Handler):
            def log_message(self, fmt, *args):
                pass

        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), SilentHandler)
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
            for tabla in ("versiones_plan", "revisiones_plan", "notificaciones", "alertas_evaluacion"):
                conn.execute(f"DELETE FROM {tabla}")
            conn.execute("DELETE FROM planificaciones")
            existe_importados = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='correos_importados'"
            ).fetchone()
            if existe_importados:
                conn.execute("DELETE FROM correos_importados")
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
                raw = response.read()
                content_type = response.headers.get("Content-Type", "")
                data = json.loads(raw or b"{}") if "application/json" in content_type else raw
                return response.status, data, dict(response.headers)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
                try:
                    data = json.loads(raw or b"{}")
                except json.JSONDecodeError:
                    data = {"raw": raw.decode("utf-8", "replace")}
                return exc.code, data, dict(exc.headers)
            finally:
                exc.close()

    def login(self, username):
        status, _, _ = self.request(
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

    def crear_plan(self, estado="enviada", usuario_id=None, ruta=None):
        return self.db.guardar_planificacion(
            usuario_id or self.teacher,
            "planificacion.docx",
            self.workspace / "planificacion.docx",
            "docx",
            {
                "asignatura": "Lengua y Literatura",
                "curso": "7° básico",
                "docente_nombre": "Docente de prueba",
                "nombre_unidad": "Unidad de prueba",
                "ruta": ruta if ruta is not None else [{"objetivo": "Clase 1"}],
                "evaluaciones": [],
            },
            estado=estado,
        )

    def test_docente_recibe_solo_sus_notificaciones(self):
        propia = self.db.registrar_notificacion(None, "docente@example.cl", "Propia", "Contenido propio")
        self.db.registrar_notificacion(None, "otro@example.cl", "Ajena", "Contenido ajeno")
        self.db.registrar_notificacion(None, "utp@example.cl", "UTP", "Contenido UTP")

        status, data, _ = self.request("GET", "/api/notificaciones", token=self.login("docente"))
        self.assertEqual(status, 200)
        self.assertIn("notificaciones", data)
        self.assertEqual([n["id"] for n in data["notificaciones"]], [propia])

        status, data_utp, _ = self.request("GET", "/api/notificaciones", token=self.login("utp"))
        self.assertEqual(status, 200)
        self.assertEqual(len(data_utp["notificaciones"]), 3)

    def test_descarga_archivo_original_devuelve_los_bytes(self):
        contenido = b"archivo-original-de-prueba\x00\xff"
        (self.workspace / "planificacion.docx").write_bytes(contenido)
        plan_id = self.crear_plan()

        status, data, headers = self.request(
            "GET", f"/api/planificaciones/{plan_id}/archivo", token=self.login("docente")
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data, contenido)
        self.assertIn("attachment", headers.get("Content-Disposition", ""))

    def test_reenviar_correo_funciona_y_solo_para_utp(self):
        nid = self.db.registrar_notificacion(None, "docente@example.cl", "Asunto", "Cuerpo")
        status, data, _ = self.request(
            "POST", f"/api/notificaciones/{nid}/reenviar",
            b"{}", {"Content-Type": "application/json"}, self.login("utp"),
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["estado"], "outbox")
        self.assertEqual(self.db.listar_notificaciones(1)[0]["estado"], "outbox")

        status, _, _ = self.request(
            "POST", f"/api/notificaciones/{nid}/reenviar",
            b"{}", {"Content-Type": "application/json"}, self.login("docente"),
        )
        self.assertEqual(status, 403)

    def test_version_rechaza_planes_aprobados_o_cerrados(self):
        body, headers = self.multipart("correccion.docx", ARCHIVO.read_bytes())
        for estado in ("aprobada", "cerrada"):
            with self.subTest(estado=estado):
                plan_id = self.crear_plan(estado=estado)
                status, data, _ = self.request(
                    "POST", f"/api/planificaciones/{plan_id}/version", body, headers, self.login("docente")
                )
                self.assertEqual(status, 409, data)
                plan = self.db.obtener_plan(plan_id)
                self.assertEqual(plan["estado"], estado)
                self.assertEqual(plan["version"], 1)

    def test_avance_rechaza_planes_que_no_estan_aprobados(self):
        for estado in ("enviada", "observada", "cerrada"):
            with self.subTest(estado=estado):
                plan_id = self.crear_plan(estado=estado)
                status, data, _ = self.request(
                    "POST", f"/api/planificaciones/{plan_id}/avance",
                    json.dumps({"ejecutadas": [0]}).encode(),
                    {"Content-Type": "application/json"}, self.login("docente"),
                )
                self.assertEqual(status, 409, data)
                plan = self.db.obtener_plan(plan_id)
                self.assertEqual(plan["estado"], estado)
                self.assertEqual(plan["porcentaje_avance"], 0)

    def test_importar_dos_veces_el_mismo_adjunto_no_duplica(self):
        correos = [{
            "remitente": "docente@example.cl",
            "asunto": "Planificación de unidad",
            "adjuntos": [{"nombre": "planificacion.docx", "contenido": ARCHIVO.read_bytes()}],
        }]
        token = self.login("utp")
        with mock.patch.object(self.server.emails, "revisar_bandeja", return_value=correos):
            status, primera, _ = self.request(
                "POST", "/api/bandeja", b"{}", {"Content-Type": "application/json"}, token
            )
            self.assertEqual(status, 200, primera)
            status, segunda, _ = self.request(
                "POST", "/api/bandeja", b"{}", {"Content-Type": "application/json"}, token
            )
        self.assertEqual(status, 200, segunda)
        self.assertEqual(len(primera["importadas"]), 1)
        self.assertEqual(segunda["importadas"], [])
        self.assertEqual(len(self.db.listar_planificaciones()), 1)
        self.assertTrue(any("ya importado" in item["resultado"] for item in segunda["otros"]))

    def test_importaciones_concurrentes_del_mismo_adjunto_crean_un_plan(self):
        correos = [{
            "remitente": "docente@example.cl",
            "asunto": "Planificación de unidad",
            "adjuntos": [{"nombre": "planificacion.docx", "contenido": ARCHIVO.read_bytes()}],
        }]
        token = self.login("utp")
        barrera = threading.Barrier(2)
        parsear_original = self.server.parsear_archivo

        def parsear_sincronizado(path, tipo):
            barrera.wait(timeout=15)
            return parsear_original(path, tipo)

        with mock.patch.object(self.server.emails, "revisar_bandeja", return_value=correos), \
             mock.patch.object(self.server, "parsear_archivo", side_effect=parsear_sincronizado):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futuros = [
                    pool.submit(
                        self.request, "POST", "/api/bandeja", b"{}",
                        {"Content-Type": "application/json"}, token,
                    )
                    for _ in range(2)
                ]
                respuestas = [futuro.result(timeout=60) for futuro in futuros]

        for status, data, _ in respuestas:
            self.assertEqual(status, 200, data)
        self.assertEqual(sum(len(data["importadas"]) for _, data, _ in respuestas), 1)
        self.assertEqual(
            sum("ya importado" in item["resultado"] for _, data, _ in respuestas for item in data["otros"]),
            1,
        )
        self.assertEqual(len(self.db.listar_planificaciones()), 1)

    def test_mismo_archivo_de_dos_docentes_no_se_omite(self):
        token = self.login("utp")
        for remitente in ("docente@example.cl", "otro@example.cl"):
            correos = [{
                "remitente": remitente,
                "asunto": "Planificación de unidad",
                "adjuntos": [{"nombre": "planificacion.docx", "contenido": ARCHIVO.read_bytes()}],
            }]
            with mock.patch.object(self.server.emails, "revisar_bandeja", return_value=correos):
                status, data, _ = self.request(
                    "POST", "/api/bandeja", b"{}", {"Content-Type": "application/json"}, token
                )
            self.assertEqual(status, 200, data)
            self.assertEqual(len(data["importadas"]), 1, remitente)
        self.assertEqual(len(self.db.listar_planificaciones()), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
