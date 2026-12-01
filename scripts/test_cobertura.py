# -*- coding: utf-8 -*-
"""Pruebas deterministas de Bases Curriculares y cobertura curricular.

No tocan la base de datos ni el servidor: solo leen los documentos reales del
colegio y el catálogo de OA generado por `scripts/importar_bases.py`.
"""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import bases_curriculares as bases
import cobertura
from parser_docx import parsear_archivo
from parser_plan_anual import parse_plan_anual

PLAN_ANUAL = ROOT / "Documentos" / "PLAN ANUAL HISTORIA 2026.docx"
UNIDAD_4 = ROOT / "Documentos" / "3 y 4 Basico" / "PLANIFICACION_UNIDAD_4_HISTORIA_3_Y_4_BASICO.docx"


class BasesTest(unittest.TestCase):
    def test_catalogo_disponible(self):
        v = bases.version()
        self.assertTrue(v["disponible"], "Falta data/bases_curriculares/bases.json")
        self.assertGreater(v["oa"], 900)

    def test_cursos_de_texto(self):
        self.assertEqual(bases.cursos_de("1° Y 2° BÁSICO"), ["1° básico", "2° básico"])
        self.assertEqual(bases.cursos_de("PLAN ANUAL 7º Y 8º"), ["7° básico", "8° básico"])
        self.assertEqual(bases.cursos_de("sin curso"), [])

    def test_grupo_de_asignatura(self):
        self.assertEqual(bases.grupo_de("HISTORIA, GEOGRAFÍA Y CIENCIAS SOCIALES"), "historia")
        self.assertEqual(bases.grupo_de("Historia geografía y ciencias sociales"), "historia")
        self.assertEqual(bases.grupo_de("Lengua y Literatura"), "lenguaje")
        self.assertEqual(bases.grupo_de("Educación Física y Salud"), "edfisica")

    def test_oa_depende_del_curso(self):
        tercero = bases.oa("historia", "3° básico", 1)
        cuarto = bases.oa("historia", "4° básico", 1)
        self.assertIn("griega", tercero["descripcion"].lower())
        self.assertIn("maya", cuarto["descripcion"].lower())

    def test_oa_inexistente(self):
        self.assertFalse(bases.existe("historia", "3° básico", 99))

    def test_cursos_que_contienen(self):
        # OA 17 y 18 de Historia solo existen en 4° básico.
        self.assertEqual(bases.cursos_que_contienen(
            "historia", 17, ["3° básico", "4° básico"]), ["4° básico"])


class CoberturaPlanAnualTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = parse_plan_anual(PLAN_ANUAL)
        cls.resultado = cobertura.evaluar_plan_anual(cls.plan)

    def test_estado_general(self):
        self.assertEqual(self.resultado["estado"], "con_observaciones")
        self.assertEqual(len(self.plan["unidades"]), 4)

    def test_bloques_esperados(self):
        titulos = [b["titulo"] for b in self.resultado["bloques"]]
        self.assertIn("Estructura del plan anual", titulos)
        self.assertIn("Semanas y objetivos de clase", titulos)
        self.assertIn("OA y Bases Curriculares", titulos)

    def test_oa_validos_en_bases(self):
        bloque = next(b for b in self.resultado["bloques"]
                      if b["titulo"] == "OA y Bases Curriculares")
        self.assertEqual(bloque["estado"], "ok")

    def test_atribucion_unidad_3_a_cuarto(self):
        self.assertEqual(self.resultado["atribucion_cursos"]["UNIDAD 3 MAYAS, AZTECAS E INCAS"],
                         "4° básico")

    def test_unidad_4_compartida(self):
        bloque = next(b for b in self.resultado["bloques"]
                      if b["titulo"] == "Atribución de unidades a cursos")
        texto = " ".join(bloque["detalles"])
        self.assertIn("DERECHOS Y DEBERES", texto)
        self.assertIn("compartida", texto)

    def test_semanas_sin_contenido(self):
        bloque = next(b for b in self.resultado["bloques"]
                      if b["titulo"] == "Semanas y objetivos de clase")
        self.assertIn("21, 22, 31", " ".join(bloque["detalles"]))


class CoberturaUnidadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan_anual = {"id": 7, "datos": parse_plan_anual(PLAN_ANUAL)}
        cls.unidad = parsear_archivo(UNIDAD_4, "docx")

    def test_sin_plan_anual(self):
        r = cobertura.comparar_unidad(self.unidad, None)
        self.assertFalse(r["disponible"])
        self.assertEqual(r["estado"], "sin_plan_anual")

    def test_compara_unidad_4(self):
        r = cobertura.comparar_unidad(self.unidad, self.plan_anual)
        self.assertTrue(r["disponible"])
        self.assertEqual(r["plan_anual_id"], 7)
        self.assertIsNotNone(r["unidad_anual"])
        self.assertEqual(r["unidad_anual"]["nombre"], "UNIDAD 4 DERECHOS Y DEBERES")

    def test_periodo_usa_semanas(self):
        r = cobertura.comparar_unidad(self.unidad, self.plan_anual)
        bloque = next(b for b in r["bloques"] if b["titulo"] == "Período")
        self.assertEqual(bloque["estado"], "ok")
        self.assertIn("semanas", " ".join(bloque["detalles"]).lower())

    def test_identificacion_asignatura(self):
        r = cobertura.comparar_unidad(self.unidad, self.plan_anual)
        bloque = next(b for b in r["bloques"] if b["titulo"] == "Asignatura y curso")
        self.assertEqual(bloque["estado"], "ok")

    def test_buscar_plan_anual_por_asignatura_y_curso(self):
        anual = {"id": 3, "asignatura": "Historia, Geografía y Ciencias Sociales",
                 "cursos": "3° básico, 4° básico", "anio": 2026, "actualizado_en": 1}
        otro = {"id": 4, "asignatura": "Matemática", "cursos": "3° básico, 4° básico",
                "anio": 2026, "actualizado_en": 2}
        elegido = cobertura.buscar_plan_anual([otro, anual], "Historia", "3° y 4° básico")
        self.assertEqual(elegido["id"], 3)

    def test_semana_de_fecha(self):
        inicio = cobertura.inicio_anio_escolar(2026)
        self.assertEqual(inicio, date(2026, 3, 2))
        self.assertEqual(cobertura.semana_de("2026-03-02", inicio), 1)
        self.assertEqual(cobertura.semana_de("2026-10-05", inicio), 32)
        self.assertIsNone(cobertura.semana_de("", inicio))


if __name__ == "__main__":
    unittest.main()
