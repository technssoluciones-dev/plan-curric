# -*- coding: utf-8 -*-
"""Pruebas aisladas del flujo de calendarios mensuales en PlanCurric."""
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
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
CALENDARIO = ROOT / "Documentos" / "CALENDARIO DE EVALUACIONES Noviembre 4TO (1).docx"
if not CALENDARIO.is_file():
    CALENDARIO = ROOT / "CALENDARIO DE EVALUACIONES Noviembre 4TO (1).docx"


class CalendarioFlujoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="plancurric-calendario-flujo-", ignore_cleanup_errors=True)
        cls.workspace = Path(cls.temp.name)
        shutil.copytree(ROOT / "app", cls.workspace / "app", ignore=shutil.ignore_patterns("__pycache__"))
        _real = str(ROOT / "app")
        for _n in ("db", "emails", "server", "analyzer", "cronograma", "alertas",
                   "parser_docx", "parser_calendario", "parser_plan_anual"):
            sys.modules.pop(_n, None)
        sys.path[:] = [p for p in sys.path if p != _real]
        sys.path.insert(0, str(cls.workspace / "app"))

        import alertas
        import db
        import server

        cls.db = db
        cls.server = server
        if not str(db.DB_PATH).startswith(str(cls.temp.name)):
            raise RuntimeError("La prueba intentó usar la base de datos real")
        cls.alertas = alertas
        cls.teacher = db.crear_usuario(
            "Docente Calendario", "calendario@example.cl", "profesor", "clave-temporal",
            asignaturas="Matemáticas, Tecnología", usuario="calendario",
        )
        cls.other = db.crear_usuario(
            "Otro Docente", "otro-calendario@example.cl", "profesor", "clave-temporal", usuario="otro-calendario"
        )
        cls.utp = db.crear_usuario(
            "UTP Calendario", "utp-calendario@example.cl", "utp", "clave-temporal", usuario="utp-calendario"
        )
        cls.email_mock = mock.patch.object(
            server.emails, "enviar", return_value=("outbox", "prueba aislada")
        ).start()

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
        mock.patch.stopall()
        sys.path.remove(str(cls.workspace / "app"))
        cls.temp.cleanup()

    def setUp(self):
        conn = self.db.get_conn()
        try:
            for tabla in ("alertas_calendario", "evaluaciones_calendario", "calendarios_evaluacion"):
                existe = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabla,)
                ).fetchone()
                if existe:
                    conn.execute(f"DELETE FROM {tabla}")
            conn.execute("DELETE FROM notificaciones")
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
                data = json.loads(raw or b"{}")
                return response.status, data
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
        body = json.dumps({"usuario": username, "password": "clave-temporal"}).encode()
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=30)
        conn.request("POST", "/api/login", body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        response.read()
        cookie = response.getheader("Set-Cookie")
        conn.close()
        self.assertIsNotNone(cookie)
        return cookie.split(";", 1)[0].split("=", 1)[1]

    def multipart(self, fields, filename, content):
        boundary = "----" + uuid.uuid4().hex
        out = io.BytesIO()
        for name, value in fields.items():
            out.write(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
            )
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

    def subir_calendario(self, token, fields=None):
        body, headers = self.multipart(
            fields or {}, CALENDARIO.name, CALENDARIO.read_bytes()
        )
        return self.request("POST", "/api/calendarios", body, headers, token)

    def test_utp_sube_calendario_y_la_segunda_subida_actualiza_el_mismo_id(self):
        token = self.login("utp-calendario")
        status, primero = self.subir_calendario(token, {"docente_id": str(self.teacher)})
        self.assertEqual(status, 200, primero)
        self.assertFalse(primero["actualizada"])
        self.assertEqual(primero["calendario"]["mes"], "2026-11")
        self.assertEqual(primero["calendario"]["curso"], "4° básico")
        self.assertEqual(len(primero["calendario"]["evaluaciones"]), 15)

        status, segundo = self.subir_calendario(token, {"docente_id": str(self.teacher)})
        self.assertEqual(status, 200, segundo)
        self.assertTrue(segundo["actualizada"])
        self.assertEqual(segundo["calendario"]["id"], primero["calendario"]["id"])
        self.assertEqual(len(self.db.listar_calendarios()), 1)

    def test_docente_solo_ve_sus_calendarios_en_el_cronograma(self):
        token_utp = self.login("utp-calendario")
        self.subir_calendario(token_utp, {"docente_id": str(self.teacher)})

        status, propios = self.request("GET", "/api/cronograma", token=self.login("calendario"))
        self.assertEqual(status, 200)
        self.assertEqual(len(propios["evaluaciones"]), 15)
        self.assertTrue(all(item["docente"] == "Docente Calendario" for item in propios["evaluaciones"]))
        self.assertTrue(all(item["origen"] == "calendario" for item in propios["evaluaciones"]))

        status, ajenos = self.request("GET", "/api/cronograma", token=self.login("otro-calendario"))
        self.assertEqual(status, 200)
        self.assertEqual(ajenos["evaluaciones"], [])

    def test_edita_fecha_y_estado_de_una_evaluacion_del_calendario(self):
        token_utp = self.login("utp-calendario")
        _, subida = self.subir_calendario(token_utp, {"docente_id": str(self.teacher)})
        calendario_id = subida["calendario"]["id"]
        evaluacion_id = subida["calendario"]["evaluaciones"][0]["evaluacion_id"]

        status, resultado = self.request(
            "POST", f"/api/calendarios/{calendario_id}/evaluacion",
            json.dumps({"evaluacion_id": evaluacion_id, "fecha": "2026-11-28", "realizada": True}).encode(),
            {"Content-Type": "application/json"}, token_utp,
        )
        self.assertEqual(status, 200, resultado)
        self.assertEqual(resultado["evaluacion"]["fecha"], "2026-11-28")
        self.assertTrue(resultado["evaluacion"]["realizada"])

    def test_docente_sube_como_dueno_e_ignora_otro_docente_enviado(self):
        token = self.login("calendario")
        status, subida = self.subir_calendario(token, {"docente_id": str(self.other)})
        self.assertEqual(status, 200, subida)
        self.assertEqual(subida["calendario"]["usuario_id"], self.teacher)
        self.assertEqual(self.db.listar_calendarios(usuario_id=self.other), [])

    def test_utp_exige_docente_activo_y_no_guarda_archivo_invalido(self):
        token = self.login("utp-calendario")
        status, error = self.subir_calendario(token)
        self.assertEqual(status, 400, error)
        self.assertEqual(self.db.listar_calendarios(), [])
        status, error = self.subir_calendario(token, {"docente_id": str(self.utp)})
        self.assertEqual(status, 400, error)
        self.assertEqual(self.db.listar_calendarios(), [])

    def test_docente_no_puede_editar_calendario_ajeno(self):
        token_utp = self.login("utp-calendario")
        _, subida = self.subir_calendario(token_utp, {"docente_id": str(self.teacher)})
        calendario = subida["calendario"]
        status, error = self.request(
            "POST", f"/api/calendarios/{calendario['id']}/evaluacion",
            json.dumps({
                "evaluacion_id": calendario["evaluaciones"][0]["evaluacion_id"],
                "fecha": "2026-11-28", "realizada": True,
            }).encode(),
            {"Content-Type": "application/json"}, self.login("otro-calendario"),
        )
        self.assertEqual(status, 403, error)
        self.assertFalse(self.db.obtener_calendario(calendario["id"])["evaluaciones"][0]["realizada"])

    def test_actualizacion_conserva_estado_de_evaluacion_identica(self):
        token = self.login("utp-calendario")
        _, subida = self.subir_calendario(token, {"docente_id": str(self.teacher)})
        calendario = subida["calendario"]
        evaluacion_id = calendario["evaluaciones"][0]["evaluacion_id"]
        status, _ = self.request(
            "POST", f"/api/calendarios/{calendario['id']}/evaluacion",
            json.dumps({"evaluacion_id": evaluacion_id, "realizada": True}).encode(),
            {"Content-Type": "application/json"}, token,
        )
        self.assertEqual(status, 200)
        _, actualizada = self.subir_calendario(token, {"docente_id": str(self.teacher)})
        misma = next(item for item in actualizada["calendario"]["evaluaciones"]
                     if item["evaluacion_id"] == evaluacion_id)
        self.assertTrue(misma["realizada"])

    def test_alertas_de_calendario_llegan_a_utp_sin_planificacion_asociada(self):
        hoy = date(2026, 11, 29)
        self.db.guardar_calendario(
            self.teacher, "2026-12", "4° básico", "calendario.docx", self.workspace / "calendario.docx",
            "huella-prueba", [{
                "fecha": "2026-12-02", "asignatura": "Matemáticas", "descripcion": "Prueba", "realizada": False,
            }],
        )
        resultado = self.alertas.verificar_alertas(hoy)
        self.assertEqual(resultado["revisadas"], 1)
        self.assertEqual(resultado["alertas"], 1)
        notificaciones = self.db.listar_notificaciones()
        self.assertEqual(len(notificaciones), 1)
        self.assertIsNone(notificaciones[0]["plan_id"])
        self.assertIn("Prueba", notificaciones[0]["cuerpo"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
