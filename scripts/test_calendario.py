# -*- coding: utf-8 -*-
"""Pruebas aisladas del importador de calendarios mensuales de evaluaciones."""
import importlib
import sys
import tempfile
import unittest
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parent.parent
CALENDARIO_REAL = ROOT / "Documentos" / "CALENDARIO DE EVALUACIONES Noviembre 4TO (1).docx"
if not CALENDARIO_REAL.is_file():
    CALENDARIO_REAL = ROOT / "CALENDARIO DE EVALUACIONES Noviembre 4TO (1).docx"


class CalendarioMensualTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_dir = ROOT / "app"
        if str(cls.app_dir) not in sys.path:
            sys.path.insert(0, str(cls.app_dir))
        cls.parser = importlib.import_module("parser_calendario")

    def test_lee_el_calendario_real_por_dia_asignatura_y_descripcion(self):
        datos = self.parser.parse_calendario(str(CALENDARIO_REAL))
        self.assertEqual(datos["mes"], "2026-11")
        self.assertEqual(datos["curso"], "4° básico")
        self.assertEqual(len(datos["evaluaciones"]), 15)
        del_dia_12 = [e for e in datos["evaluaciones"] if e["fecha"] == "2026-11-12"]
        self.assertEqual(
            [(e["asignatura"], e["descripcion"]) for e in del_dia_12],
            [("Matemáticas", "Evaluación Fracciones"), ("Tecnología", "Proyecto Mi Puente")],
        )
        self.assertTrue(all(e["realizada"] is False for e in datos["evaluaciones"]))

    def test_reconoce_varias_asignaturas_en_una_misma_celda(self):
        with tempfile.TemporaryDirectory(prefix="plancurric-calendario-") as tmp:
            path = Path(tmp) / "calendario.docx"
            doc = Document()
            doc.add_paragraph("MES DE FEBRERO 2027")
            doc.add_paragraph("CURSO 2° MEDIO")
            table = doc.add_table(rows=3, cols=5)
            filas = [
                ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes"],
                ["01", "02", "03", "04", "05"],
                ["Lenguaje\nPrueba de comprensión\nCiencias\nLaboratorio", "", "", "", ""],
            ]
            for row, valores in zip(table.rows, filas):
                for cell, valor in zip(row.cells, valores):
                    cell.text = valor
            doc.save(str(path))

            datos = self.parser.parse_calendario(str(path))
            self.assertEqual(datos["mes"], "2027-02")
            self.assertEqual(datos["curso"], "2° medio")
            self.assertEqual(
                [(e["fecha"], e["asignatura"], e["descripcion"]) for e in datos["evaluaciones"]],
                [
                    ("2027-02-01", "Lenguaje", "Prueba de comprensión"),
                    ("2027-02-01", "Ciencias", "Laboratorio"),
                ],
            )

    def test_usa_asignaturas_del_docente_y_avisa_fechas_invalidas(self):
        with tempfile.TemporaryDirectory(prefix="plancurric-calendario-") as tmp:
            path = Path(tmp) / "calendario.docx"
            doc = Document()
            doc.add_paragraph("MES DE NOVIEMBRE 2026")
            doc.add_paragraph("CURSO 4° BÁSICO")
            table = doc.add_table(rows=3, cols=5)
            filas = [
                ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes"],
                ["31", "", "", "", ""],
                ["Filosofía\nDebate", "", "", "", ""],
            ]
            for row, valores in zip(table.rows, filas):
                for cell, valor in zip(row.cells, valores):
                    cell.text = valor
            doc.save(str(path))

            datos = self.parser.parse_calendario(str(path), asignaturas="Filosofía")
            self.assertEqual(datos["evaluaciones"], [])
            self.assertTrue(any("31/11/2026" in aviso for aviso in datos["advertencias"]))

    def test_obtiene_mes_y_curso_desde_el_nombre_si_faltan_en_el_cuerpo(self):
        with tempfile.TemporaryDirectory(prefix="plancurric-calendario-") as tmp:
            path = Path(tmp) / "CALENDARIO Diciembre 2026 3TO.docx"
            doc = Document()
            table = doc.add_table(rows=3, cols=5)
            filas = [
                ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes"],
                ["01", "", "", "", ""],
                ["Matemáticas\nEvaluación", "", "", "", ""],
            ]
            for row, valores in zip(table.rows, filas):
                for cell, valor in zip(row.cells, valores):
                    cell.text = valor
            doc.save(str(path))

            datos = self.parser.parse_calendario(str(path))
            self.assertEqual(datos["mes"], "2026-12")
            self.assertEqual(datos["curso"], "3° básico")
            self.assertEqual(datos["evaluaciones"][0]["fecha"], "2026-12-01")


if __name__ == "__main__":
    unittest.main(verbosity=2)
