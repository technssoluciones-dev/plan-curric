# -*- coding: utf-8 -*-
"""Pruebas aisladas de configuración del Jefe/a de UTP y envío de correo a docentes."""
import email
import email.header
import importlib
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ConfigEmailTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="plancurric-cfg-", ignore_cleanup_errors=True)
        cls.base = Path(cls.temp.name)
        cls.app_dir = cls.base / "app"
        shutil.copytree(ROOT / "app", cls.app_dir, ignore=shutil.ignore_patterns("__pycache__"))
        (cls.base / "web").mkdir(parents=True, exist_ok=True)
        _real = str(ROOT / "app")
        for _n in ("db", "emails", "server", "analyzer", "cronograma", "alertas",
                   "parser_docx", "parser_calendario", "parser_plan_anual"):
            sys.modules.pop(_n, None)
        sys.path[:] = [p for p in sys.path if p != _real]
        sys.path.insert(0, str(cls.app_dir))

        cls.db = importlib.import_module("db")
        if not str(cls.db.DB_PATH).startswith(str(cls.temp.name)):
            raise RuntimeError("La prueba intentó usar la base de datos real")
        cls.emails = importlib.import_module("emails")
        cls.server = importlib.import_module("server")

        cls.utp_id = cls.db.crear_usuario(
            "Jefa/jefe UTP", "utp-inicial@colegio-los-andes.cl", "utp", "clave-temporal", usuario="utp"
        )
        cls.prof_id = cls.db.crear_usuario(
            "María González", "maria.gonzalez@colegio-los-andes.cl", "profesor", "clave-temporal", usuario="maria"
        )
        cls.utp_token = cls.db.crear_sesion(cls.utp_id)
        cls.prof_token = cls.db.crear_sesion(cls.prof_id)

        cls.httpd = cls.server.ThreadingHTTPServer(("127.0.0.1", 0), cls.server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        sys.path.remove(str(cls.app_dir))
        cls.temp.cleanup()

    def setUp(self):
        cfg_file = self.base / "config.json"
        if cfg_file.exists():
            cfg_file.unlink()
        for eml in self.db.OUTBOX_DIR.glob("*.eml"):
            eml.unlink()
        conn = self.db.get_conn()
        try:
            conn.execute("DELETE FROM planificaciones")
            conn.execute("DELETE FROM notificaciones")
            conn.execute("UPDATE usuarios SET nombre=?, email=? WHERE id=?",
                         ("Jefa/jefe UTP", "utp-inicial@colegio-los-andes.cl", self.utp_id))
            conn.commit()
        finally:
            conn.close()

    def req(self, method, path, body=None, token=None):
        headers = {}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["Cookie"] = f"sesion={token}"
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_get_y_post_config_utp_sincroniza_usuario(self):
        st, data = self.req("GET", "/api/config", token=self.utp_token)
        self.assertEqual(st, 200)
        self.assertEqual(data["config"]["utp_email"], "utp-inicial@colegio-los-andes.cl")
        self.assertEqual(data["config"]["utp_nombre"], "Jefa/jefe UTP")

        st, res = self.req("POST", "/api/config", {
            "utp_nombre": "Ana Morales (UTP)",
            "utp_email": "ana.utp@colegio-los-andes.cl",
            "smtp": {"host": "", "port": 587, "usuario": "envios@colegio-los-andes.cl", "from": "envios@colegio-los-andes.cl", "tls": True},
        }, token=self.utp_token)
        self.assertEqual(st, 200)
        self.assertEqual(res["config"]["utp_nombre"], "Ana Morales (UTP)")
        self.assertEqual(res["config"]["utp_email"], "ana.utp@colegio-los-andes.cl")
        self.assertEqual(res["utp_usuario"]["email"], "ana.utp@colegio-los-andes.cl")

        utp_db = self.db.buscar_usuario_por_id(self.utp_id)
        self.assertEqual(utp_db["nombre"], "Ana Morales (UTP)")
        self.assertEqual(utp_db["email"], "ana.utp@colegio-los-andes.cl")

    def test_post_config_valida_email_y_colision(self):
        st, _ = self.req("POST", "/api/config", {"utp_email": "correo-invalido"}, token=self.utp_token)
        self.assertEqual(st, 400)

        st, _ = self.req("POST", "/api/config", {"utp_email": "maria.gonzalez@colegio-los-andes.cl"}, token=self.utp_token)
        self.assertEqual(st, 409)

    def test_enviar_email_a_docente_con_nombre_y_reply_to_utp(self):
        self.req("POST", "/api/config", {
            "utp_nombre": "Carlos Jefe UTP",
            "utp_email": "jefe.utp@colegio-los-andes.cl",
            "smtp": {"host": "", "port": 587, "usuario": "area.utp@colegio-los-andes.cl", "from": "area.utp@colegio-los-andes.cl", "tls": True},
        }, token=self.utp_token)

        st, res = self.req("POST", "/api/config/probar-email", {
            "docente_nombre": "María González",
            "destino": "maria.gonzalez@colegio-los-andes.cl",
            "asunto": "Recordatorio planificación Unidad 4",
            "mensaje": "Por favor revisar los indicadores de la clase 3.",
        }, token=self.utp_token)
        self.assertEqual(st, 200)
        self.assertEqual(res["estado"], "outbox")
        self.assertEqual(res["docente_nombre"], "María González")
        self.assertEqual(res["destino"], "maria.gonzalez@colegio-los-andes.cl")

        emls = list(self.db.OUTBOX_DIR.glob("*.eml"))
        self.assertEqual(len(emls), 1)
        msg = email.message_from_bytes(emls[0].read_bytes())
        self.assertIn("Carlos Jefe UTP", msg["From"])
        self.assertIn("area.utp@colegio-los-andes.cl", msg["From"])
        self.assertEqual(msg["Reply-To"], "jefe.utp@colegio-los-andes.cl")
        self.assertEqual(email.utils.parseaddr(msg["To"])[1], "maria.gonzalez@colegio-los-andes.cl")
        to_decodificado = str(email.header.make_header(email.header.decode_header(msg["To"])))
        self.assertIn("María González", to_decodificado)
        self.assertTrue(msg["Message-ID"])
        self.assertTrue(msg["Date"])
        self.assertEqual(msg["MIME-Version"], "1.0")
        self.assertEqual(msg["Content-Language"], "es-CL")
        asunto_decodificado = str(email.header.make_header(email.header.decode_header(msg["Subject"])))
        self.assertEqual(asunto_decodificado, "Recordatorio planificación Unidad 4")

        cuerpo = msg.get_payload(0).get_payload(decode=True).decode("utf-8")
        self.assertIn("Estimado/a María González,", cuerpo)
        self.assertIn("Por favor revisar los indicadores de la clase 3.", cuerpo)
        self.assertIn("Carlos Jefe UTP (jefe.utp@colegio-los-andes.cl)", cuerpo)

        notas = self.db.listar_notificaciones(10)
        self.assertEqual(len(notas), 1)
        self.assertEqual(notas[0]["destino"], "maria.gonzalez@colegio-los-andes.cl")

    def test_envio_prueba_con_nombre_docente_sin_mensaje_personalizado(self):
        self.req("POST", "/api/config", {
            "utp_nombre": "Carlos Jefe UTP",
            "utp_email": "jefe.utp@colegio-los-andes.cl",
            "smtp": {"host": "", "port": 587, "usuario": "area.utp@colegio-los-andes.cl", "from": "area.utp@colegio-los-andes.cl", "tls": True},
        }, token=self.utp_token)

        st, res = self.req("POST", "/api/config/probar-email", {
            "docente_nombre": "Pedro Soto",
            "destino": "pedro.soto@colegio-los-andes.cl",
        }, token=self.utp_token)
        self.assertEqual(st, 200)
        self.assertEqual(res["estado"], "outbox")
        emls = list(self.db.OUTBOX_DIR.glob("*.eml"))
        self.assertEqual(len(emls), 1)
        msg = email.message_from_bytes(emls[0].read_bytes())
        cuerpo = msg.get_payload(0).get_payload(decode=True).decode("utf-8")
        self.assertIn("Estimado/a Pedro Soto,", cuerpo)
        self.assertIn("Carlos Jefe UTP (jefe.utp@colegio-los-andes.cl)", cuerpo)

    def test_validaciones_y_permisos_probar_email(self):
        st, _ = self.req("POST", "/api/config/probar-email", {"destino": "x@colegio-los-andes.cl"}, token=self.prof_token)
        self.assertEqual(st, 403)

        st, _ = self.req("POST", "/api/config/probar-email", {"docente_nombre": "Pedro", "destino": ""}, token=self.utp_token)
        self.assertEqual(st, 400)

        st, _ = self.req("POST", "/api/config/probar-email", {"docente_nombre": "Pedro", "destino": "no-es-correo"}, token=self.utp_token)
        self.assertEqual(st, 400)

    def _multipart(self, fields, filename, content):
        boundary = "----PlanCurricBoundary123"
        parts = []
        for k, v in fields.items():
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"archivo\"; filename=\"{filename}\"\r\n"
            "Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n".encode("utf-8")
            + content + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"}

    def test_guardar_docente_sin_password_y_notificar_al_subir_planificacion(self):
        # 1. Guardar docente en Configuración (nombre, asignaturas, email) sin password
        st, nuevo = self.req("POST", "/api/usuarios", {
            "nombre": "Laura Díaz",
            "asignaturas": "Ciencias Naturales, Biología",
            "email": "laura.diaz@colegio-los-andes.cl",
            "rol": "profesor",
        }, token=self.utp_token)
        self.assertEqual(st, 200, nuevo)
        laura_id = nuevo["id"]

        # Validación de email al editar
        st, _ = self.req("POST", f"/api/usuarios/{laura_id}", {"email": "invalido"}, token=self.utp_token)
        self.assertEqual(st, 400)

        # Configurar UTP antes de subir
        self.req("POST", "/api/config", {
            "utp_nombre": "Carlos Jefe UTP",
            "utp_email": "jefe.utp@colegio-los-andes.cl",
            "smtp": {"host": "", "port": 587, "usuario": "area.utp@colegio-los-andes.cl", "from": "area.utp@colegio-los-andes.cl", "tls": True},
        }, token=self.utp_token)

        # 2. Subir planificación seleccionando a Laura Díaz
        docx_path = next((ROOT / "Documentos").rglob("Planificacion*.docx"))
        body, headers = self._multipart({"usuario_id": str(laura_id)}, docx_path.name, docx_path.read_bytes())
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/planificaciones",
            data=body,
            headers={**headers, "Cookie": f"sesion={self.utp_token}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            subida = json.loads(resp.read().decode("utf-8"))

        self.assertEqual(subida["planificacion"]["usuario_id"], laura_id)
        self.assertIsNotNone(subida["email_docente"])
        self.assertEqual(subida["email_docente"]["destino"], "laura.diaz@colegio-los-andes.cl")
        self.assertEqual(subida["email_docente"]["estado"], "outbox")

        notas = self.db.listar_notificaciones(20)
        destinos = [n["destino"] for n in notas]
        self.assertIn("laura.diaz@colegio-los-andes.cl", destinos)
        nota_laura = next(n for n in notas if n["destino"] == "laura.diaz@colegio-los-andes.cl")
        self.assertIn("Estimado/a Laura Díaz,", nota_laura["cuerpo"])
        self.assertIn("será revisada por UTP", nota_laura["cuerpo"])
        self.assertNotIn("/100", nota_laura["cuerpo"])
        self.assertNotIn("Aprobable con ajustes", nota_laura["cuerpo"])

        # Verificar el .eml enviado a Laura incluye Reply-To del Jefe UTP
        emls_laura = [p for p in self.db.OUTBOX_DIR.glob("*.eml") if "laura.diaz@colegio-los-andes.cl" in p.name]
        self.assertEqual(len(emls_laura), 1)
        msg = email.message_from_bytes(emls_laura[0].read_bytes())
        self.assertEqual(email.utils.parseaddr(msg["To"])[1], "laura.diaz@colegio-los-andes.cl")
        self.assertEqual(msg["Reply-To"], "jefe.utp@colegio-los-andes.cl")

    def test_subir_sin_docente_asignado_no_envia_email_docente(self):
        docx_path = next((ROOT / "Documentos").rglob("Planificacion*.docx"))
        body, headers = self._multipart({}, docx_path.name, docx_path.read_bytes())
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/planificaciones",
            data=body,
            headers={**headers, "Cookie": f"sesion={self.utp_token}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            subida = json.loads(resp.read().decode("utf-8"))
        self.assertIsNone(subida["email_docente"])

    def test_decidir_retroalimentacion_no_envia_a_utp_y_envia_al_docente_asignado(self):
        self.req("POST", "/api/config", {
            "utp_nombre": "Carlos Jefe UTP",
            "utp_email": "jefe.utp@colegio-los-andes.cl",
            "smtp": {"host": "", "port": 587, "usuario": "area.utp@colegio-los-andes.cl", "from": "area.utp@colegio-los-andes.cl", "tls": True},
        }, token=self.utp_token)

        # Subir sin asignar docente (queda con usuario_id = UTP)
        docx_path = next((ROOT / "Documentos").rglob("Planificacion*.docx"))
        body, headers = self._multipart({}, docx_path.name, docx_path.read_bytes())
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/planificaciones",
            data=body,
            headers={**headers, "Cookie": f"sesion={self.utp_token}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            subida = json.loads(resp.read().decode("utf-8"))
        pid = subida["id"]

        # Sin seleccionar docente, debe rechazar 400 y no enviar retroalimentación a jefe.utp@colegio-los-andes.cl
        st, err = self.req("POST", f"/api/planificaciones/{pid}/decidir", {
            "accion": "observar",
            "mensaje": "Falta OA 9",
        }, token=self.utp_token)
        self.assertEqual(st, 400, err)

        # Seleccionando al docente en el modal de decisión, reasigna el plan y envía a su email
        st, dec = self.req("POST", f"/api/planificaciones/{pid}/decidir", {
            "accion": "observar",
            "mensaje": "Falta OA 9",
            "usuario_id": self.prof_id,
        }, token=self.utp_token)
        self.assertEqual(st, 200, dec)
        self.assertEqual(dec["email"]["destino"], "maria.gonzalez@colegio-los-andes.cl")

        emls_prof = [p for p in self.db.OUTBOX_DIR.glob("*.eml") if "maria.gonzalez@colegio-los-andes.cl" in p.name]
        self.assertEqual(len(emls_prof), 1)
        msg = email.message_from_bytes(emls_prof[0].read_bytes())
        self.assertEqual(email.utils.parseaddr(msg["To"])[1], "maria.gonzalez@colegio-los-andes.cl")
        self.assertEqual(msg["Reply-To"], "jefe.utp@colegio-los-andes.cl")
        cuerpo = msg.get_payload(0).get_payload(decode=True).decode("utf-8")
        self.assertIn("Falta OA 9", cuerpo)
        self.assertNotIn("/100", cuerpo)
        self.assertNotIn("Puntaje", cuerpo)
        self.assertNotIn("⚠", cuerpo)

        # Segundo envío: solo el mensaje del sistema, sin texto de UTP
        st, dec2 = self.req("POST", f"/api/planificaciones/{pid}/decidir", {
            "accion": "observar",
            "modo": "sistema",
            "usuario_id": self.prof_id,
        }, token=self.utp_token)
        self.assertEqual(st, 200, dec2)
        emls_prof = sorted(self.db.OUTBOX_DIR.glob("*maria.gonzalez@colegio-los-andes.cl*.eml"))
        msg2 = email.message_from_bytes(emls_prof[-1].read_bytes())
        cuerpo2 = msg2.get_payload(0).get_payload(decode=True).decode("utf-8")
        self.assertNotIn("Falta OA 9", cuerpo2)
        self.assertNotIn("/100", cuerpo2)
        self.assertIn("Recibimos tu planificación", cuerpo2)

        # Tercer envío: solo mi mensaje, sin sugerencias del sistema
        st, dec3 = self.req("POST", f"/api/planificaciones/{pid}/decidir", {
            "accion": "observar",
            "modo": "propio",
            "mensaje": "Revisa la evaluación formativa.",
            "usuario_id": self.prof_id,
        }, token=self.utp_token)
        self.assertEqual(st, 200, dec3)
        emls_prof = sorted(self.db.OUTBOX_DIR.glob("*maria.gonzalez@colegio-los-andes.cl*.eml"))
        cuerpo3 = email.message_from_bytes(emls_prof[-1].read_bytes()).get_payload(0).get_payload(decode=True).decode("utf-8")
        self.assertIn("Revisa la evaluación formativa.", cuerpo3)
        self.assertNotIn("Para aprobarla, revisa estos puntos:", cuerpo3)

        # Verificar que el plan quedó reasignado al docente
        st, plan_res = self.req("GET", f"/api/planificaciones/{pid}", token=self.utp_token)
        self.assertEqual(st, 200)
        self.assertEqual(plan_res["planificacion"]["usuario_id"], self.prof_id)
        sugerido = plan_res["planificacion"].get("mensaje_sugerido") or ""
        self.assertIn("Recibimos tu planificación", sugerido)
        self.assertNotIn("/100", sugerido)
        self.assertIn("bloques_sugeridos", plan_res["planificacion"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
