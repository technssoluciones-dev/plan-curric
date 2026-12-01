# -*- coding: utf-8 -*-
"""Pruebas aisladas de las alertas de evaluación para UTP."""
import importlib
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class AlertasEvaluacionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="plancurric-alertas-", ignore_cleanup_errors=True)
        cls.app_dir = Path(cls.temp.name) / "app"
        shutil.copytree(ROOT / "app", cls.app_dir, ignore=shutil.ignore_patterns("__pycache__"))
        _real = str(ROOT / "app")
        for _n in ("db", "emails", "server", "analyzer", "cronograma", "alertas",
                   "parser_docx", "parser_calendario", "parser_plan_anual"):
            sys.modules.pop(_n, None)
        sys.path[:] = [p for p in sys.path if p != _real]
        sys.path.insert(0, str(cls.app_dir))
        cls.db = importlib.import_module("db")
        if not str(cls.db.DB_PATH).startswith(str(cls.temp.name)):
            raise RuntimeError("La prueba intentó usar la base de datos real")
        cls.cronograma = importlib.import_module("cronograma")
        cls.emails = importlib.import_module("emails")
        cls.alertas = importlib.import_module("alertas")
        cls.server = importlib.import_module("server")
        cls.teacher = cls.db.crear_usuario(
            "Docente de prueba", "docente@example.cl", "profesor", "clave-temporal", usuario="docente"
        )
        cls.utp = cls.db.crear_usuario(
            "UTP activa", "utp-activa@example.cl", "utp", "clave-temporal", usuario="utp-activa"
        )
        cls.inactive_utp = cls.db.crear_usuario(
            "UTP inactiva", "utp-inactiva@example.cl", "utp", "clave-temporal", usuario="utp-inactiva"
        )
        cls.db.actualizar_usuario(cls.inactive_utp, activo=0)

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(str(cls.app_dir))
        cls.temp.cleanup()

    def setUp(self):
        conn = self.db.get_conn()
        try:
            conn.execute("DELETE FROM planificaciones")
            conn.execute("DELETE FROM notificaciones")
            conn.execute("DELETE FROM alertas_evaluacion")
            conn.commit()
        finally:
            conn.close()
        self.email_patch = mock.patch.object(
            self.emails, "enviar", return_value=("outbox", "correo aislado de prueba")
        )
        self.email_mock = self.email_patch.start()

    def tearDown(self):
        self.email_patch.stop()

    def crear_plan(self, evaluaciones):
        evaluaciones = self.cronograma.conservar_control_evaluaciones(evaluaciones, evaluaciones)
        datos = {
            "asignatura": "Lengua y Literatura",
            "curso": "7° básico",
            "docente_nombre": "Docente de prueba",
            "nombre_unidad": "Unidad de prueba",
            "evaluaciones": evaluaciones,
        }
        return self.db.guardar_planificacion(
            self.teacher, "planificacion.docx", Path(self.temp.name) / "planificacion.docx", "docx", datos
        )

    def notificaciones_alerta(self):
        return [
            item for item in self.db.listar_notificaciones(100)
            if item["asunto"].startswith("PlanCurric: evaluación")
        ]

    def test_alerta_tres_dias_antes_y_no_se_duplica(self):
        self.crear_plan([{
            "tipo": "Sumativa",
            "instrumento": "Prueba escrita",
            "procedimiento": "Aplicar al final de la unidad.",
            "fecha": "2026-11-12",
        }])
        resultado = self.alertas.verificar_alertas(date(2026, 11, 9))
        self.assertEqual(resultado["alertas"], 1)
        self.assertEqual(resultado["destinos"], 1)
        notas = self.notificaciones_alerta()
        self.assertEqual(len(notas), 1)
        self.assertEqual(notas[0]["destino"], "utp-activa@example.cl")
        self.assertEqual(notas[0]["estado"], "outbox")
        self.assertIn("3 días", notas[0]["cuerpo"])

        resultado = self.alertas.verificar_alertas(date(2026, 11, 9))
        self.assertEqual(resultado["alertas"], 0)
        self.assertEqual(len(self.notificaciones_alerta()), 1)

    def test_no_alerta_sin_fecha_realizada_vencida_o_lejana(self):
        self.crear_plan([
            {"tipo": "Sin fecha", "instrumento": "Oral", "procedimiento": "Durante la unidad."},
            {"tipo": "Realizada", "instrumento": "Prueba", "procedimiento": "Aplicada.", "fecha": "2026-11-12", "realizada": True},
            {"tipo": "Vencida", "instrumento": "Prueba", "procedimiento": "Aplicada.", "fecha": "2026-11-08"},
            {"tipo": "Lejana", "instrumento": "Prueba", "procedimiento": "Aplicada.", "fecha": "2026-11-20"},
        ])
        resultado = self.alertas.verificar_alertas(date(2026, 11, 9))
        self.assertEqual(resultado["alertas"], 0)
        self.assertEqual(self.notificaciones_alerta(), [])

    def test_avisa_en_cada_umbral_sin_repetir_el_mismo_dia(self):
        self.crear_plan([{
            "tipo": "Sumativa", "instrumento": "Prueba", "procedimiento": "Aplicación.", "fecha": "2026-11-12"
        }])
        for hoy in (date(2026, 11, 9), date(2026, 11, 10), date(2026, 11, 11), date(2026, 11, 12)):
            self.alertas.verificar_alertas(hoy)
        self.assertEqual(len(self.notificaciones_alerta()), 4)
        self.alertas.verificar_alertas(date(2026, 11, 12))
        self.assertEqual(len(self.notificaciones_alerta()), 4)
        self.alertas.verificar_alertas(date(2026, 11, 13))
        self.assertEqual(len(self.notificaciones_alerta()), 4)

    def test_cambio_de_fecha_genera_una_alerta_nueva(self):
        plan_id = self.crear_plan([{
            "tipo": "Sumativa", "instrumento": "Prueba", "procedimiento": "Aplicación.", "fecha": "2026-11-12"
        }])
        self.alertas.verificar_alertas(date(2026, 11, 9))
        plan = self.db.obtener_plan(plan_id)
        plan["evaluaciones"][0]["fecha"] = "2026-11-13"
        self.db.actualizar_plan(plan_id, evaluaciones=plan["evaluaciones"])
        self.alertas.verificar_alertas(date(2026, 11, 10))
        self.assertEqual(len(self.notificaciones_alerta()), 2)

    def test_alerta_fallida_libera_la_clave_y_se_reintenta(self):
        self.crear_plan([{
            "tipo": "Sumativa",
            "instrumento": "Prueba escrita",
            "procedimiento": "Aplicación.",
            "fecha": "2026-11-12",
        }])
        self.email_mock.return_value = ("error", "SMTP no disponible")
        primero = self.alertas.verificar_alertas(date(2026, 11, 9))
        self.assertEqual(self.notificaciones_alerta()[0]["estado"], "error")
        self.assertEqual(primero["alertas"], 0)
        self.assertEqual(primero["errores"], 1)

        self.email_mock.return_value = ("outbox", "reintento aislado")
        segundo = self.alertas.verificar_alertas(date(2026, 11, 9))
        self.assertEqual(segundo["alertas"], 1)
        self.assertEqual(segundo["errores"], 0)
        self.assertEqual(len(self.notificaciones_alerta()), 2)
        self.assertEqual(self.notificaciones_alerta()[0]["estado"], "outbox")

    def test_servidor_inicia_y_detiene_el_verificador(self):
        stop_event = mock.Mock()
        hilo = mock.Mock()
        servidor = mock.Mock()
        servidor.serve_forever.side_effect = KeyboardInterrupt
        with mock.patch.object(self.server.emails, "cargar_config", return_value={"puerto": 8765, "smtp": {"host": "smtp.example"}, "imap": {"host": "imap.example"}}), \
             mock.patch.object(self.server, "seed_inicial"), \
             mock.patch.object(self.server, "ThreadingHTTPServer", return_value=servidor), \
             mock.patch.object(self.server.alertas, "iniciar_verificador", return_value=(stop_event, hilo)) as iniciar:
            self.server.main()
        iniciar.assert_called_once_with()
        servidor.serve_forever.assert_called_once_with()
        servidor.server_close.assert_called_once_with()
        stop_event.set.assert_called_once_with()
        hilo.join.assert_called_once_with(timeout=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
