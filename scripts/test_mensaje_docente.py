# -*- coding: utf-8 -*-
"""Pruebas del mensaje de retroalimentación dirigido al docente.

El correo debe hablar de secciones del documento y de acciones concretas,
sin puntajes, criterios internos ni símbolos del panel de UTP.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import analyzer


def _plan_artes():
    """Caso real: 8 clases en 10+ semanas, evaluaciones sin procedimiento."""
    habilidades = "Observar y describir obras de arte"
    indicadores = ("Identifican elementos del volumen en obras tridimensionales; "
                   "describen el proceso de modelado; aplican técnicas de construcción "
                   "con materiales diversos; evalúan su trabajo y el de sus pares.")
    ruta = [{
        "oa": [1], "objetivo": "Explorar el volumen en materiales maleables",
        "habilidades": habilidades, "indicadores": indicadores, "adecuacion": "",
    } for _ in range(8)]
    return {
        "asignatura": "ARTES VISUALES",
        "curso": "1° Y 2° BÁSICO",
        "docente_nombre": "Valeria Pinto",
        "nombre_unidad": "UNIDAD 4: EL VOLUMEN: MODELADO Y CONSTRUCCIÓN",
        "fecha_inicio": "2026-03-02",
        "fecha_cierre": "2026-05-15",
        "cantidad_clases": 8,
        "oa_basales": [1],
        "oat": [1],
        "ruta": ruta,
        "estrategias": ["Aprendizaje basado en proyectos", "Trabajo colaborativo"],
        "materiales": "Sala de artes, plasticina, cartón y tijeras.",
        "evaluaciones": [
            {"tipo": "Sumativa", "instrumento": "Rúbrica", "procedimiento": "",
             "oa_evaluados": [1]},
            {"tipo": "Sumativa", "instrumento": "Lista de cotejo", "procedimiento": "",
             "oa_evaluados": []},
        ],
    }


class MensajeDocenteTest(unittest.TestCase):
    def setUp(self):
        self.plan = _plan_artes()
        self.analisis = analyzer.analizar(self.plan)
        self.texto = analyzer.texto_retroalimentacion(self.analisis, self.plan)

    def test_no_usa_puntajes_ni_jerga_del_panel(self):
        for prohibido in ("/100", " pts", "Aprobable", "⚠", "✖", "ℹ",
                          "filas", "crítico", "Puntaje"):
            self.assertNotIn(prohibido, self.texto, f"no debería aparecer: {prohibido}")

    def test_habla_por_secciones_del_documento(self):
        self.assertIn("Período y cantidad de clases", self.texto)
        self.assertIn("Evaluaciones", self.texto)
        self.assertIn("Adecuaciones e inclusión", self.texto)

    def test_explica_el_problema_de_carga_en_lenguaje_simple(self):
        self.assertIn("8 clases", self.texto)
        self.assertIn("clases por semana", self.texto)
        self.assertIn("Revisa las fechas de inicio y cierre", self.texto)

    def test_explica_que_falta_en_evaluaciones(self):
        self.assertIn("2 evaluaciones", self.texto)
        self.assertIn("procedimiento", self.texto)
        self.assertIn("formativa", self.texto)

    def test_sugerencias_van_separadas_de_lo_obligatorio(self):
        self.assertIn("Para aprobarla, revisa estos puntos:", self.texto)
        self.assertIn("Además, te sugerimos (opcional):", self.texto)
        self.assertIn("Habilidades por clase", self.texto)

    def test_no_incluye_la_firma_del_correo(self):
        self.assertNotIn("Equipo Técnico Pedagógico", self.texto)
        self.assertTrue(self.texto.startswith("Estimado/a Valeria Pinto:"))

    def test_reconoce_lo_que_esta_bien_sin_inventar(self):
        self.assertIn("Está bien encaminada", self.texto)
        self.assertIn("los OA de la unidad están declarados", self.texto)

    def test_bloques_no_repiten_la_evaluacion_formativa(self):
        bloques = analyzer.bloques_retroalimentacion(self.analisis, self.plan)
        titulos = [b["titulo"] for b in bloques]
        self.assertNotIn("Evaluación formativa", titulos)
        lineas_eval = next(b["lineas"] for b in bloques if b["titulo"] == "Evaluaciones")
        texto_eval = " ".join(lineas_eval).lower()
        self.assertEqual(texto_eval.count("agrega al menos una instancia formativa"), 1)

    def test_sin_alertas_no_inventa_pendientes(self):
        plan_ok = _plan_artes()
        plan_ok.update({
            "fecha_inicio": "2026-03-02", "fecha_cierre": "2026-04-10",
            "cantidad_clases": 6,
            "ruta": [{
                "oa": [1], "objetivo": f"Objetivo {i}",
                "habilidades": f"Habilidad {i}", "indicadores": f"Indicador {i} " * 3,
                "adecuacion": "Adecuación DUA",
            } for i in range(6)],
            "evaluaciones": [
                {"tipo": "Formativa", "instrumento": "Guía", "procedimiento": "Aplicación",
                 "oa_evaluados": [1]},
                {"tipo": "Sumativa", "instrumento": "Rúbrica", "procedimiento": "Presentación",
                 "oa_evaluados": [1]},
            ],
        })
        analisis = analyzer.analizar(plan_ok)
        self.assertEqual(analisis["criterios"][1]["estado"], "ok")
        texto = analyzer.texto_retroalimentacion(analisis, plan_ok)
        self.assertNotIn("Para aprobarla", texto)


if __name__ == "__main__":
    unittest.main(verbosity=2)
