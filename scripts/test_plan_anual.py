# -*- coding: utf-8 -*-
"""Pruebas del parser de Plan Anual con el documento real del colegio."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from parser_plan_anual import parse_plan_anual

PLAN = ROOT / "Documentos" / "PLAN ANUAL HISTORIA 2026.docx"
if not PLAN.is_file():
    PLAN = ROOT / "PLAN ANUAL HISTORIA 2026.docx"


class PlanAnualTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = parse_plan_anual(PLAN)

    def test_metadatos(self):
        self.assertEqual(self.plan["anio"], 2026)
        self.assertEqual(self.plan["asignatura"], "Historia, Geografía y Ciencias Sociales")
        self.assertEqual(self.plan["cursos"], ["3° básico", "4° básico"])

    def test_cuatro_unidades(self):
        self.assertEqual(len(self.plan["unidades"]), 4)
        self.assertEqual(
            [u["nombre"] for u in self.plan["unidades"]],
            [
                "UNIDAD 1 UBICACIÓN CHILE Y EL MUNDO",
                "UNIDAD 2 GRECIA Y ROMA",
                "UNIDAD 3 MAYAS, AZTECAS E INCAS",
                "UNIDAD 4 DERECHOS Y DEBERES",
            ],
        )

    def test_semanas_por_unidad(self):
        rangos = [(u["semana_inicio"], u["semana_fin"]) for u in self.plan["unidades"]]
        self.assertEqual(rangos, [(1, 10), (11, 20), (23, 30), (32, 41)])
        self.assertEqual(self.plan["diagnostico"]["semanas_con_contenido"], 38)

    def test_huecos_de_semanas(self):
        self.assertEqual(self.plan["diagnostico"]["semanas_sin_contenido"], [21, 22, 31])

    def test_oa_y_repetidos(self):
        diag = self.plan["diagnostico"]
        self.assertEqual(diag["oa_total"], 25)
        self.assertEqual(diag["oa_unicos"], 18)
        self.assertTrue({1, 2, 3, 4, 5, 11, 14}.issubset(set(diag["oa_repetidos"])))

    def test_unidad_3_reutiliza_numeros_con_otra_descripcion(self):
        unidad3 = self.plan["unidades"][2]
        oa1 = next(o for o in unidad3["oas"] if o["numero"] == 1)
        self.assertIn("maya", oa1["descripcion"].lower())
        unidad2 = self.plan["unidades"][1]
        oa1_u2 = next(o for o in unidad2["oas"] if o["numero"] == 1)
        self.assertIn("griega", oa1_u2["descripcion"].lower())

    def test_objetivos_permanentes(self):
        permanentes = self.plan["objetivos_permanentes"]
        self.assertIsNotNone(permanentes)
        self.assertTrue({6, 10, 11, 12}.issubset(set(permanentes["oas"])))

    def test_objetivos_de_clase(self):
        primera = self.plan["unidades"][0]["semanas"][0]
        self.assertEqual(primera["semana"], 1)
        self.assertIn("puntos cardinales", primera["objetivo_clase"].lower())


if __name__ == "__main__":
    unittest.main()
