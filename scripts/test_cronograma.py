# -*- coding: utf-8 -*-
"""Pruebas aisladas del cronograma de evaluaciones.

Copia app/ a un directorio temporal para no usar la base ni los datos reales.
"""
import importlib
import sys
import tempfile
import shutil
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class CronogramaEvaluacionesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="plancurric-cronograma-", ignore_cleanup_errors=True)
        cls.app_dir = Path(cls.temp.name) / "app"
        shutil.copytree(ROOT / "app", cls.app_dir, ignore=shutil.ignore_patterns("__pycache__"))
        sys.path.insert(0, str(cls.app_dir))
        cls.cronograma = importlib.import_module("cronograma")
        cls.db = importlib.import_module("db")

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(str(cls.app_dir))
        cls.temp.cleanup()

    def test_sugiere_fecha_sin_confirmarla(self):
        evaluacion = {
            "tipo": "Sumativa",
            "instrumento": "Prueba escrita",
            "procedimiento": "Aplicación el 12 de noviembre de 2026 durante la tercera clase.",
        }
        resultado = self.cronograma.preparar_evaluacion(evaluacion)
        self.assertEqual(resultado["fecha_sugerida"], "2026-11-12")
        self.assertEqual(resultado["fecha"], "")
        self.assertFalse(resultado["realizada"])

    def test_parser_sugiere_fecha_escrita_en_la_evaluacion(self):
        from docx import Document
        from parser_docx import parse_docx

        documento = Document()
        tabla = documento.add_table(rows=3, cols=4)
        valores = [
            ["Seleccionar tipo de evaluación", "", "", ""],
            ["Tipo de evaluación", "OA evaluados", "Instrumento", "Procedimiento"],
            ["Sumativa", "OA 4", "Prueba escrita", "Aplicación el 12 de noviembre de 2026."],
        ]
        for fila, contenido in zip(tabla.rows, valores):
            for celda, texto in zip(fila.cells, contenido):
                celda.text = texto
        salida = Path(self.temp.name) / "evaluacion-con-fecha.docx"
        documento.save(str(salida))

        datos = parse_docx(str(salida))
        self.assertEqual(len(datos["evaluaciones"]), 1)
        self.assertEqual(datos["evaluaciones"][0].get("fecha_sugerida"), "2026-11-12")
        self.assertEqual(datos["evaluaciones"][0].get("fecha"), "")

    def test_sugiere_fecha_numerica_desde_el_procedimiento(self):
        evaluacion = {"procedimiento": "La prueba se aplicará el 07/12/2026."}
        resultado = self.cronograma.preparar_evaluacion(evaluacion)
        self.assertEqual(resultado["fecha_sugerida"], "2026-12-07")
        self.assertEqual(resultado["fecha"], "")

    def test_conserva_fecha_y_estado_de_una_evaluacion_igual(self):
        anterior = {
            "id": "evaluacion-estable",
            "tipo": "Sumativa",
            "instrumento": "Prueba escrita",
            "procedimiento": "Aplicación durante la tercera clase.",
            "fecha": "2026-11-12",
            "realizada": True,
        }
        nueva = {
            "tipo": "Sumativa",
            "instrumento": "Prueba escrita",
            "procedimiento": "Aplicación durante la tercera clase.",
        }
        resultado = self.cronograma.conservar_control_evaluaciones([anterior], [nueva])
        self.assertEqual(resultado[0]["fecha"], "2026-11-12")
        self.assertTrue(resultado[0]["realizada"])

    def test_evaluaciones_identicas_tienen_identificadores_distintos(self):
        evaluacion = {"tipo": "Formativa", "instrumento": "Observación", "procedimiento": "Durante la clase."}
        resultado = self.cronograma.conservar_control_evaluaciones([], [evaluacion, dict(evaluacion)])
        self.assertNotEqual(resultado[0]["id"], resultado[1]["id"])

    def test_evaluacion_modificada_no_hereda_fecha_confirmada(self):
        anterior = {
            "tipo": "Sumativa",
            "instrumento": "Prueba escrita",
            "procedimiento": "Aplicación durante la tercera clase.",
            "fecha": "2026-11-12",
            "realizada": True,
        }
        nueva = {
            "tipo": "Sumativa",
            "instrumento": "Rúbrica",
            "procedimiento": "Aplicación durante la tercera clase.",
        }
        resultado = self.cronograma.conservar_control_evaluaciones([anterior], [nueva])
        self.assertEqual(resultado[0]["fecha"], "")
        self.assertFalse(resultado[0]["realizada"])

    def test_ignora_fechas_invalidas_y_fechas_pasadas_en_alertas(self):
        self.assertEqual(self.cronograma.normalizar_fecha("31/02/2026"), "")
        self.assertEqual(self.cronograma.dias_restantes("2026-11-29", date(2026, 11, 30)), -1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
