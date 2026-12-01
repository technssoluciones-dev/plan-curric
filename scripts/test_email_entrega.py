# -*- coding: utf-8 -*-
"""Pruebas de entregabilidad del correo saliente (cabeceras y nombre visible)."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_TEMP = tempfile.TemporaryDirectory(prefix="plancurric-email-", ignore_cleanup_errors=True)
_APP = Path(_TEMP.name) / "app"
shutil.copytree(ROOT / "app", _APP, ignore=shutil.ignore_patterns("__pycache__"))
_REAL = str(ROOT / "app")
for _n in ("db", "emails", "server", "analyzer", "cronograma", "alertas",
           "parser_docx", "parser_calendario", "parser_plan_anual"):
    sys.modules.pop(_n, None)
sys.path[:] = [p for p in sys.path if p != _REAL]
sys.path.insert(0, str(_APP))

import emails


class _SMTPFalso:
    """Captura el mensaje sin abrir conexión real."""

    ultimo = None

    def __init__(self, *args, **kwargs):
        pass

    def starttls(self, **kwargs):
        pass

    def login(self, *args, **kwargs):
        pass

    def send_message(self, msg, from_addr=None, to_addrs=None):
        _SMTPFalso.ultimo = {"msg": msg, "from": from_addr, "to": to_addrs}

    def quit(self):
        pass


def _config(usuario="area.utp@gmail.com", remitente="area.utp@gmail.com", utp_nombre="Jefa/jefe UTP"):
    return {
        "colegio": "Colegio",
        "utp_nombre": utp_nombre,
        "utp_email": "jefa.utp@gmail.com",
        "smtp": {
            "host": "smtp.gmail.com", "port": 587, "usuario": usuario,
            "password": "x", "from": remitente, "tls": True,
        },
        "api_email": {},
        "firma": "UTP",
    }


class EmailEntregaTest(unittest.TestCase):
    def _enviar(self, cfg, **kwargs):
        _SMTPFalso.ultimo = None
        with mock.patch.object(emails, "cargar_config", return_value=cfg), \
             mock.patch.object(emails.smtplib, "SMTP", _SMTPFalso), \
             mock.patch.object(emails.smtplib, "SMTP_SSL", _SMTPFalso):
            estado, detalle = emails.enviar("docente@colegio-los-andes.cl", "Aviso", "Cuerpo", **kwargs)
        return estado, detalle, _SMTPFalso.ultimo

    def test_nombre_generico_con_webmail_no_usa_cargo_institucional(self):
        estado, _, capturado = self._enviar(_config())
        self.assertEqual(estado, "enviada")
        self.assertIn("PlanCurric", capturado["msg"]["From"])
        self.assertNotIn("Coordinaci", capturado["msg"]["From"])
        self.assertIn("area.utp@gmail.com", capturado["msg"]["From"])

    def test_nombre_real_se_conserva(self):
        _, _, capturado = self._enviar(_config(utp_nombre="Ana Morales"))
        self.assertIn("Ana Morales", capturado["msg"]["From"])

    def test_cabeceras_minimas_para_no_caer_en_spam(self):
        _, _, capturado = self._enviar(_config(), destino_nombre="María González")
        msg = capturado["msg"]
        self.assertEqual(msg["MIME-Version"], "1.0")
        self.assertEqual(msg["Content-Language"], "es-CL")
        self.assertTrue(msg["Date"])
        self.assertTrue(msg["Message-ID"])
        self.assertIn("docente@colegio-los-andes.cl", msg["To"])
        self.assertEqual(capturado["from"], "area.utp@gmail.com")
        self.assertEqual(capturado["to"], ["docente@colegio-los-andes.cl"])

    def test_avisa_cuando_el_remitente_no_coincide_con_la_cuenta_smtp(self):
        _, detalle, _ = self._enviar(_config(remitente="no-reply@colegio-los-andes.cl"))
        self.assertIn("mismo dominio", detalle)

    def test_avisa_cuando_se_envia_desde_webmail_personal(self):
        _, detalle, _ = self._enviar(_config())
        self.assertIn("webmail", detalle)
        self.assertIn("SPF", detalle)


if __name__ == "__main__":
    unittest.main()
