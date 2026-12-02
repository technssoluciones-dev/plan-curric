# -*- coding: utf-8 -*-
"""Pruebas de la cuenta A: tablas/funciones de db.py, hook de rutas, tokens y API /api/v1.

Usa una copia temporal de app/ y una base SQLite temporal (nunca la base real) y levanta
el servidor en un puerto libre dentro del propio proceso.

    python scripts/test_api.py
"""
import http.client
import json
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RUTAS_FALSAS = '''# -*- coding: utf-8 -*-
def _eco(h, usuario, partes, query):
    return h._json(200, {"usuario": usuario["usuario"], "partes": partes, "query": query})

GET = {"eco-prueba": _eco}
POST = {"eco-prueba": _eco}
'''


class ApiBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="plancurric-test-", ignore_cleanup_errors=True)
        cls.workspace = Path(cls.temp.name)
        shutil.copytree(ROOT / "app", cls.workspace / "app", ignore=shutil.ignore_patterns("__pycache__"))
        (cls.workspace / "app" / "rutas_test_fake.py").write_text(RUTAS_FALSAS, encoding="utf-8")

        _real = str(ROOT / "app")
        for nombre in list(sys.modules):
            if nombre in ("db", "emails", "server", "analyzer", "cronograma", "alertas", "cobertura",
                          "bases_curriculares", "parser_docx", "parser_calendario", "parser_plan_anual",
                          "api_tokens", "eventos") or nombre.startswith("rutas_"):
                sys.modules.pop(nombre, None)
        sys.path[:] = [p for p in sys.path if p != _real]
        sys.path.insert(0, str(cls.workspace / "app"))

        import db
        import server

        if not str(db.DB_PATH).startswith(str(cls.temp.name)):
            raise RuntimeError("La prueba intentó usar la base de datos real")
        cls.db = db
        cls.server = server
        # Módulo falso para probar el hook, y un módulo inexistente que no debe romper nada.
        server.MODULOS_RUTAS = tuple(server.MODULOS_RUTAS) + ("rutas_test_fake", "rutas_no_existe")
        server._RUTAS = None

        cls.utp_id = db.crear_usuario("UTP prueba", "utp@example.cl", "utp", "clave-utp", usuario="utp")
        cls.prof_id = db.crear_usuario("Docente prueba", "docente@example.cl", "profesor",
                                       "clave-doc", asignaturas="Lengua", usuario="docente")
        cls.prof2_id = db.crear_usuario("Docente dos", "docente2@example.cl", "profesor",
                                        "clave-doc2", usuario="docente2")
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.puerto = cls.httpd.server_address[1]
        cls.hilo = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.hilo.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.temp.cleanup()

    # ---- utilidades
    def req(self, metodo, ruta, cuerpo=None, bearer=None, sesion=None):
        headers = {}
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        if sesion:
            headers["Cookie"] = f"sesion={sesion}"
        datos = None
        if cuerpo is not None:
            datos = json.dumps(cuerpo).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=15)
        try:
            conn.request(metodo, ruta, body=datos, headers=headers)
            resp = conn.getresponse()
            crudo = resp.read()
        finally:
            conn.close()
        try:
            return resp.status, json.loads(crudo or b"{}"), crudo
        except ValueError:
            return resp.status, None, crudo

    def sesion(self, usuario_id):
        return self.db.crear_sesion(usuario_id)


class DbPlantillasYTokensTest(ApiBase):
    def test_tablas_existen(self):
        conn = self.db.get_conn()
        nombres = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        conn.close()
        self.assertIn("plantillas_observacion", nombres)
        self.assertIn("api_tokens", nombres)

    def test_plantillas_crud(self):
        pid = self.db.crear_plantilla(self.utp_id, "Objetivos", "Revisar los OA.", "objetivos")
        otra = self.db.crear_plantilla(self.utp_id, "Formato", "Completar el encabezado.", "formato")
        self.assertTrue(self.db.listar_plantillas())
        solo = self.db.listar_plantillas(categoria="objetivos")
        self.assertEqual([p["id"] for p in solo if p["id"] in (pid, otra)], [pid])
        self.assertEqual(set(solo[0]), {"id", "usuario_id", "titulo", "texto", "categoria", "creado"})
        self.assertTrue(self.db.actualizar_plantilla(pid, texto="Nuevo texto", categoria="evaluacion"))
        self.assertEqual([p for p in self.db.listar_plantillas() if p["id"] == pid][0]["texto"], "Nuevo texto")
        self.assertFalse(self.db.actualizar_plantilla(pid, campo_inexistente="x"))
        self.assertFalse(self.db.actualizar_plantilla(999999, texto="x"))
        self.assertTrue(self.db.eliminar_plantilla(pid))
        self.assertFalse(self.db.eliminar_plantilla(pid))
        self.db.eliminar_plantilla(otra)

    def test_token_se_guarda_como_hash(self):
        r = self.db.crear_token("Integración SIGE", self.utp_id)
        token = r["token"]
        conn = self.db.get_conn()
        fila = conn.execute("SELECT * FROM api_tokens WHERE id=?", (r["id"],)).fetchone()
        conn.close()
        self.assertNotEqual(fila["token_hash"], token)
        self.assertNotIn(token, json.dumps(dict(fila)))
        import hashlib
        self.assertEqual(fila["token_hash"], hashlib.sha256(token.encode()).hexdigest())
        self.assertEqual(self.db.usuario_de_token(token)["id"], self.utp_id)
        self.assertIsNotNone(
            [t for t in self.db.listar_tokens() if t["id"] == r["id"]][0]["ultimo_uso"])

    def test_usuario_de_token_no_expone_password(self):
        token = self.db.crear_token("t", self.utp_id)["token"]
        u = self.db.usuario_de_token(token)
        self.assertNotIn("password_hash", u)
        self.assertNotIn("password_salt", u)

    def test_listar_tokens_sin_hash(self):
        self.db.crear_token("visible", self.utp_id)
        for t in self.db.listar_tokens():
            self.assertEqual(set(t), {"id", "nombre", "activo", "creado", "ultimo_uso"})

    def test_token_revocado_o_invalido_falla(self):
        r = self.db.crear_token("temporal", self.utp_id)
        self.assertTrue(self.db.revocar_token(r["id"]))
        self.assertIsNone(self.db.usuario_de_token(r["token"]))
        self.assertFalse(self.db.revocar_token(999999))
        for malo in (None, "", "pc_inventado", 123):
            self.assertIsNone(self.db.usuario_de_token(malo))

    def test_token_de_usuario_inactivo_falla(self):
        uid = self.db.crear_usuario("Baja", "baja@example.cl", "utp", "clave", usuario="baja")
        token = self.db.crear_token("baja", uid)["token"]
        self.assertIsNotNone(self.db.usuario_de_token(token))
        self.db.actualizar_usuario(uid, activo=0)
        self.assertIsNone(self.db.usuario_de_token(token))


class HookDeRutasTest(ApiBase):
    def test_modulo_ausente_no_rompe_y_ruta_registrada_responde(self):
        s = self.sesion(self.prof_id)
        st, cuerpo, _ = self.req("GET", "/api/eco-prueba/7?x=1", sesion=s)
        self.assertEqual(st, 200)
        self.assertEqual(cuerpo["usuario"], "docente")
        self.assertEqual(cuerpo["partes"], ["api", "eco-prueba", "7"])
        self.assertEqual(cuerpo["query"], {"x": ["1"]})
        st, cuerpo, _ = self.req("POST", "/api/eco-prueba", cuerpo={}, sesion=s)
        self.assertEqual(st, 200)

    def test_hook_exige_sesion(self):
        st, _, _ = self.req("GET", "/api/eco-prueba")
        self.assertEqual(st, 401)
        st, _, _ = self.req("POST", "/api/eco-prueba", cuerpo={})
        self.assertEqual(st, 401)

    def test_rutas_existentes_siguen_funcionando(self):
        s = self.sesion(self.utp_id)
        st, cuerpo, _ = self.req("GET", "/api/me", sesion=s)
        self.assertEqual(st, 200)
        self.assertEqual(cuerpo["usuario"]["usuario"], "utp")
        self.assertNotIn("password_hash", cuerpo["usuario"])
        st, _, _ = self.req("GET", "/api/ruta-que-no-existe", sesion=s)
        self.assertEqual(st, 404)

    def test_v1_exige_token_de_api_no_sesion(self):
        st, _, _ = self.req("GET", "/api/v1/usuarios")
        self.assertEqual(st, 401)
        # Una cookie de sesión UTP válida NO sirve para /api/v1.
        st, _, _ = self.req("GET", "/api/v1/usuarios", sesion=self.sesion(self.utp_id))
        self.assertEqual(st, 401)
        # Un token de sesión usado como Bearer tampoco.
        st, _, _ = self.req("GET", "/api/v1/usuarios", bearer=self.sesion(self.utp_id))
        self.assertEqual(st, 401)

    def test_v1_post_es_solo_lectura(self):
        token = self.db.crear_token("lectura", self.utp_id)["token"]
        st, _, _ = self.req("POST", "/api/v1/planificaciones", cuerpo={}, bearer=token)
        self.assertEqual(st, 405)


if __name__ == "__main__":
    unittest.main(verbosity=2)
