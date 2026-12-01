# -*- coding: utf-8 -*-
import json
import sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, "app")
from parser_docx import parse_docx

ARCHIVO = Path("Documentos") / "Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx"
if not ARCHIVO.is_file():
    ARCHIVO = Path("Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx")
d = parse_docx(str(ARCHIVO))
print("asignatura:", d["asignatura"])
print("curso:", d["curso"])
print("docente:", d["docente_nombre"])
print("unidad:", d["nombre_unidad"])
print("fecha_inicio:", d["fecha_inicio"])
print("fecha_cierre:", d["fecha_cierre"])
print("clases:", d["cantidad_clases"])
print("oa_basales:", d["oa_basales"])
print("oat:", d["oat"])
print("n_ruta:", len(d["ruta"]))
if d["ruta"]:
    print("ruta[0]:", json.dumps(d["ruta"][0], ensure_ascii=False)[:400])
    print("ruta[1] objetivo:", d["ruta"][1]["objetivo"][:120])
    print("ruta[1] adecuacion:", d["ruta"][1]["adecuacion"][:80])
    print("ruta[1] habilidades:", d["ruta"][1]["habilidades"][:80])
    print("ruta[1] indicadores:", d["ruta"][1]["indicadores"][:80])
    print("ruta[1] paginas:", d["ruta"][1]["paginas"])
print("estrategias:", d["estrategias"][:8], "...")
print("materiales:", d["materiales"][:150])
print("n_eval:", len(d["evaluaciones"]))
for ev in d["evaluaciones"]:
    print("  ev:", ev)
