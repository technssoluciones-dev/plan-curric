# -*- coding: utf-8 -*-
"""Prueba de integración del plan anual (API real sobre base temporal).

Levanta el servidor en un puerto libre usando una copia de `app/` en un
directorio temporal, de modo que la base de datos real nunca se toca.
"""
import http.client
import importlib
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
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
PLAN_ANUAL = ROOT / "Documentos" / "PLAN ANUAL HISTORIA 2026.docx"
UNIDAD_4 = ROOT / "Documentos" / "3 y 4 Basico" / "PLANIFICACION_UNIDAD_4_HISTORIA_3_Y_4_BASICO.docx"


def multipart(campo, nombre, contenido):
    lim = "----" + uuid.uuid4().hex
    out = io.BytesIO()
    out.write(
        f"--{lim}\r\nContent-Disposition: form-data; name=\"{campo}\"; filename=\"{nombre}\"\r\n"
        "Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n".encode())
    out.write(contenido)
    out.write(f"\r\n--{lim}--\r\n".encode())
    return out.getvalue(), {"Content-Type": f"multipart/form-data; boundary={lim}"}


class PlanAnualApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="plancurric-anual-", ignore_cleanup_errors=True)
        cls.app_dir = Path(cls.temp.name) / "app"
        shutil.copytree(ROOT / "app", cls.app_dir, ignore=shutil.ignore_patterns("__pycache__"))
        _real = str(ROOT / "app")
        for _n in ("db", "emails", "server", "analyzer", "cronograma", "alertas",
                   "parser_docx", "parser_calendario", "parser_plan_anual",
                   "bases_curriculares", "cobertura"):
            sys.modules.pop(_n, None)
        sys.path[:] = [p for p in sys.path if p != _real]
        sys.path.insert(0, str(cls.app_dir))
        cls.db = importlib.import_module("db")
        if not str(cls.db.DB_PATH).startswith(cls.temp.name):
            raise RuntimeError("La prueba intentó usar la base de datos real")
        cls.server = importlib.import_module("server")
        cls.server.WEB_DIR = ROOT / "web"
        # El catálogo de Bases vive en el proyecto real, no en la copia temporal.
        import bases_curriculares
        bases_curriculares.CATALOGO_PATH = ROOT / "data" / "bases_curriculares" / "bases.json"
        bases_curriculares._cache["mtime"] = None
        cls.parser_docx = importlib.import_module("parser_docx")

        cls.utp = cls.db.crear_usuario(
            "UTP de prueba", "utp@example.cl", "utp", "clave-utp", usuario="utp-prueba")
        cls.profesor = cls.db.crear_usuario(
            "Profesor de prueba", "prof@example.cl", "profesor", "clave-prof", usuario="prof-prueba")

        cls.httpd = cls.server.ThreadingHTTPServer(("127.0.0.1", 0), cls.server.Handler)
        cls.puerto = cls.httpd.server_address[1]
        cls.hilo = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.hilo.start()
        cls.cookie_utp = cls._login("utp-prueba", "clave-utp")
        cls.cookie_prof = cls._login("prof-prueba", "clave-prof")

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.hilo.join(timeout=3)
        sys.path.remove(str(cls.app_dir))
        cls.temp.cleanup()

    @classmethod
    def _login(cls, usuario, password):
        conn = http.client.HTTPConnection("127.0.0.1", cls.puerto, timeout=20)
        conn.request("POST", "/api/login",
                     json.dumps({"usuario": usuario, "password": password}),
                     {"Content-Type": "application/json"})
        resp = conn.getresponse()
        cuerpo = resp.read()
        assert resp.status == 200, f"login {usuario}: {resp.status} {cuerpo[:200]}"
        cookies = [p.split(";")[0].strip() for p in resp.getheader("Set-Cookie", "").split(",")]
        sesion = next(c for c in cookies if c.startswith("sesion="))
        conn.close()
        return sesion

    def req(self, metodo, ruta, data=None, headers=None, cookie=None):
        h = dict(headers or {})
        if cookie:
            h["Cookie"] = cookie
        r = urllib.request.Request(f"http://127.0.0.1:{self.puerto}{ruta}",
                                   data=data, method=metodo, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            cuerpo = e.read()
            try:
                return e.code, json.loads(cuerpo or b"{}")
            except Exception:
                return e.code, {"raw": cuerpo[:300].decode("utf-8", "replace")}

    def setUp(self):
        conn = self.db.get_conn()
        try:
            conn.execute("DELETE FROM planes_anuales")
            conn.execute("DELETE FROM planificaciones")
            conn.commit()
        finally:
            conn.close()

    def previsualizar(self, cookie=None, archivo=PLAN_ANUAL):
        body, h = multipart("archivo", "plan_anual.docx", archivo.read_bytes())
        return self.req("POST", "/api/planes-anuales/previsualizar", body, h, cookie or self.cookie_utp)

    def guardar(self, token, cookie=None):
        return self.req("POST", "/api/planes-anuales",
                        json.dumps({"token": token}).encode(),
                        {"Content-Type": "application/json"}, cookie or self.cookie_utp)

    def test_profesor_no_puede_subir_plan_anual(self):
        st, d = self.previsualizar(cookie=self.cookie_prof)
        self.assertEqual(st, 403)

    def test_flujo_completo_plan_anual(self):
        st, d = self.previsualizar()
        self.assertEqual(st, 200, d)
        self.assertEqual(len(d["datos"]["unidades"]), 4)
        self.assertEqual(d["datos"]["asignatura"], "Historia, Geografía y Ciencias Sociales")
        self.assertTrue(d["bases"]["disponible"])
        self.assertIn("bloques", d["evaluacion"])

        st, guardado = self.guardar(d["token"])
        self.assertEqual(st, 200, guardado)
        self.assertFalse(guardado["actualizado"])
        plan_id = guardado["id"]

        st, lista = self.req("GET", "/api/planes-anuales", cookie=self.cookie_utp)
        self.assertEqual(st, 200)
        self.assertEqual(len(lista["planes"]), 1)
        self.assertTrue(lista["bases"]["disponible"])

        st, detalle = self.req("GET", f"/api/planes-anuales/{plan_id}", cookie=self.cookie_utp)
        self.assertEqual(st, 200)
        self.assertEqual(len(detalle["plan_anual"]["datos"]["unidades"]), 4)
        self.assertIn("bloques", detalle["plan_anual"]["evaluacion"])

        # Subir de nuevo el mismo plan lo actualiza, no lo duplica.
        st, d2 = self.previsualizar()
        st, guardado2 = self.guardar(d2["token"])
        self.assertEqual(st, 200)
        self.assertTrue(guardado2["actualizado"])
        self.assertEqual(guardado2["id"], plan_id)

        st, lista = self.req("GET", "/api/planes-anuales", cookie=self.cookie_utp)
        self.assertEqual(len(lista["planes"]), 1)

        st, borrado = self.req("POST", f"/api/planes-anuales/{plan_id}/eliminar",
                               b"{}", cookie=self.cookie_utp)
        self.assertEqual(st, 200)
        st, lista = self.req("GET", "/api/planes-anuales", cookie=self.cookie_utp)
        self.assertEqual(lista["planes"], [])

    def test_token_vencido_o_invalido(self):
        st, d = self.guardar("token-que-no-existe")
        self.assertEqual(st, 410)

    def test_archivo_invalido(self):
        body, h = multipart("archivo", "no_es_plan.txt", b"hola")
        st, d = self.req("POST", "/api/planes-anuales/previsualizar", body, h, self.cookie_utp)
        self.assertEqual(st, 400)

    def test_detalle_de_unidad_incluye_cobertura(self):
        # Primero se carga el plan anual.
        st, d = self.previsualizar()
        st, guardado = self.guardar(d["token"])
        self.assertEqual(st, 200)

        datos = self.parser_docx.parsear_archivo(UNIDAD_4, "docx")
        plan_id = self.db.guardar_planificacion(
            self.profesor, "unidad_4.docx", Path(self.temp.name) / "unidad_4.docx", "docx", datos)

        st, detalle = self.req("GET", f"/api/planificaciones/{plan_id}", cookie=self.cookie_prof)
        self.assertEqual(st, 200, detalle)
        cob = detalle["planificacion"]["cobertura"]
        self.assertTrue(cob["disponible"], cob)
        self.assertEqual(cob["unidad_anual"]["nombre"], "UNIDAD 4 DERECHOS Y DEBERES")
        self.assertIn("bloques", cob)

    def test_bases_curriculares_endpoint(self):
        st, d = self.req("GET", "/api/bases-curriculares", cookie=self.cookie_utp)
        self.assertEqual(st, 200)
        self.assertTrue(d["version"]["disponible"])
        self.assertGreater(len(d["catalogo"]), 50)


if __name__ == "__main__":
    unittest.main()
