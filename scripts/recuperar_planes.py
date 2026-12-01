# -*- coding: utf-8 -*-
"""Reconstruye planificaciones desde los archivos guardados en data/archivos/.

Se usa solo si la base quedó sin planes pero los .docx originales siguen en
data/archivos. No envía correos: deja los planes en estado "enviada" para que
UTP los revise y asigne al docente correcto.

Uso:
    python scripts/recuperar_planes.py            # muestra qué haría
    python scripts/recuperar_planes.py --aplicar  # crea los planes
"""
import hashlib
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import analyzer  # noqa: E402
import db  # noqa: E402
import parser_docx  # noqa: E402


def _normalizar(texto):
    return " ".join((texto or "").lower().split())


def _usuario_para(docente_nombre, usuarios):
    buscado = _normalizar(docente_nombre)
    if buscado and buscado not in ("por asignar", "[nombre del docente]"):
        for u in usuarios:
            if u["rol"] == "profesor" and _normalizar(u["nombre"]) == buscado:
                return u
    return next(u for u in usuarios if u["rol"] == "utp")


def _candidatos():
    vistos = {}
    for path in sorted((ROOT / "data" / "archivos").glob("*.docx")):
        if "CALENDARIO" in path.name.upper():
            continue
        huella = hashlib.sha256(path.read_bytes()).hexdigest()
        try:
            datos = parser_docx.parsear_archivo(path, "docx")
        except Exception as exc:
            print(f"  [omitido] {path.name}: {exc}")
            continue
        clave = (
            _normalizar(datos.get("asignatura")),
            _normalizar(datos.get("curso")),
            _normalizar(datos.get("docente_nombre")),
            _normalizar(datos.get("nombre_unidad")),
        )
        previo = vistos.get(clave)
        if not previo or path.stat().st_mtime > previo[0].stat().st_mtime:
            vistos[clave] = (path, datos, huella)
    return list(vistos.values())


def main(aplicar=False):
    usuarios = db.listar_usuarios(solo_activos=False)
    candidatos = _candidatos()
    print(f"Archivos únicos detectados: {len(candidatos)}\n")
    for path, datos, huella in candidatos:
        usuario = _usuario_para(datos.get("docente_nombre"), usuarios)
        analisis = analyzer.analizar(datos)
        print(f"- {path.name}")
        print(f"  {datos.get('asignatura')} · {datos.get('curso')} · "
              f"{datos.get('nombre_unidad')}")
        print(f"  docente declarado: {datos.get('docente_nombre') or '—'} | "
              f"asignar a: {usuario['nombre']} | puntaje: {analisis['puntaje']}/100")
        if not aplicar:
            continue
        ya = any(p.get("archivo_ruta") == str(path) for p in db.listar_planificaciones())
        if ya:
            print("  [ya existe]")
            continue
        plan_id = db.guardar_planificacion(
            usuario["id"], path.name, path, "docx", datos, estado="enviada"
        )
        db.actualizar_plan(plan_id, puntaje=analisis["puntaje"],
                           recomendacion=analisis["recomendacion"],
                           analisis=analisis, analizado_en=time.time())
        print(f"  [creado] plan id {plan_id}")

    if not aplicar:
        print("\nModo simulación. Ejecuta con --aplicar para crear los planes.")


if __name__ == "__main__":
    main(aplicar="--aplicar" in sys.argv)
