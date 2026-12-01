# -*- coding: utf-8 -*-
"""Descarga los Objetivos de Aprendizaje oficiales desde Currículum Nacional.

Genera `data/bases_curriculares/bases.json`, que usa `app/bases_curriculares.py`
para validar los OA del plan anual y de las planificaciones de unidad.

Fuente: https://www.curriculumnacional.cl (MINEDUC / Unidad de Currículum y Evaluación).

Uso:
    python scripts/importar_bases.py            # todas las asignaturas del colegio
    python scripts/importar_bases.py --solo historia-geografia-ciencias-sociales
"""
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESTINO = ROOT / "data" / "bases_curriculares" / "bases.json"
BASE_URL = "https://www.curriculumnacional.cl"

# Niveles del colegio (básica completa) y su ruta en el sitio.
NIVELES = {
    "1o-6o-basico": [1, 2, 3, 4, 5, 6],
    "7o-basico-2o-medio": [7, 8],
}

# Asignaturas que aparecen en los documentos del colegio.
ASIGNATURAS = {
    "artes-visuales": "Artes Visuales",
    "ciencias-naturales": "Ciencias Naturales",
    "educacion-fisica-salud": "Educación Física y Salud",
    "historia-geografia-ciencias-sociales": "Historia, Geografía y Ciencias Sociales",
    "ingles": "Inglés",
    "lenguaje-comunicacion": "Lenguaje y Comunicación",
    "lengua-literatura": "Lengua y Literatura",
    "matematica": "Matemática",
    "musica": "Música",
    "tecnologia": "Tecnología",
}

# En 7° y 8° básico Lenguaje se llama Lengua y Literatura.
ASIGNATURA_POR_NIVEL = {
    "7o-basico-2o-medio": {"lenguaje-comunicacion": "lengua-literatura"},
}

_ETIQUETA = re.compile(r'<h3[^>]*id="eje-[^"]*"[^>]*>(.*?)</h3>', re.S)
_BLOQUE = re.compile(
    r'<h4 class="wrapper-title-oa[^"]*">\s*<span class="oa-title">(.*?)</span>.*?'
    r'<div class="[^"]*field--name-description[^"]*">(.*?)</div>\s*'
    r'(?=<a href="[^"]*" class="link-more">|<div class="item-wrapper|</div>\s*</div>)',
    re.S,
)
_CODIGO = re.compile(r"\b([A-Z]{2,6}\s?\d{0,2}\s?OA\s?\d{1,2})\b", re.I)


def _norm(texto):
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").split())


def _limpio(fragmento_html):
    texto = re.sub(r"<[^>]+>", " ", fragmento_html or "")
    texto = html.unescape(texto)
    return " ".join(texto.split())


def _get(url, intentos=3):
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 PlanCurric"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                return resp.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError) as exc:
            if i == intentos - 1:
                raise
            time.sleep(1.5 * (i + 1))


def _parsear_pagina(pagina):
    """Devuelve [{numero, codigo, eje, descripcion}] de una página de curso."""
    # Posiciones de cada eje para asignar el eje vigente a cada OA.
    ejes = [(m.start(), _limpio(m.group(1))) for m in _ETIQUETA.finditer(pagina)]
    oas = []
    for m in _BLOQUE.finditer(pagina):
        etiqueta = _limpio(m.group(1))
        descripcion = _limpio(m.group(2))
        cod = _CODIGO.search(etiqueta)
        if not cod or not descripcion:
            continue
        codigo = " ".join(cod.group(1).upper().split())
        num = re.search(r"OA\s*\.?\s*(\d{1,2})", codigo, re.I)
        if not num:
            continue
        eje = ""
        for pos, nombre in ejes:
            if pos < m.start():
                eje = nombre
            else:
                break
        oas.append({
            "numero": int(num.group(1)),
            "codigo": codigo,
            "eje": eje,
            "descripcion": descripcion,
        })
    # Sin duplicados por (eje, numero, descripción).
    vistos, unicos = set(), []
    for oa in oas:
        clave = (oa["eje"], oa["numero"], _norm(oa["descripcion"]))
        if clave not in vistos:
            vistos.add(clave)
            unicos.append(oa)
    return unicos


def main():
    solo = None
    if "--solo" in sys.argv:
        solo = sys.argv[sys.argv.index("--solo") + 1]

    datos = {
        "fuente": BASE_URL,
        "generado_en": date.today().isoformat(),
        "niveles": {},
    }
    errores = []
    total = 0
    for nivel_slug, cursos in NIVELES.items():
        for numero in cursos:
            nivel = f"{numero}° básico"
            datos["niveles"].setdefault(nivel, {})
            for slug, nombre in ASIGNATURAS.items():
                if solo and solo != slug:
                    continue
                if nivel_slug == "7o-basico-2o-medio" and slug == "lenguaje-comunicacion":
                    continue  # en 7° y 8° la asignatura es Lengua y Literatura
                if nivel_slug == "1o-6o-basico" and slug == "lengua-literatura":
                    continue
                slug_nivel = ASIGNATURA_POR_NIVEL.get(nivel_slug, {}).get(slug, slug)
                if slug == "ingles" and numero <= 4:
                    slug_nivel = "ingles-propuesta"  # 1° a 4° básico usa la propuesta de Inglés
                url = f"{BASE_URL}/curriculum/{nivel_slug}/{slug_nivel}/{numero}-basico"
                try:
                    pagina = _get(url)
                except Exception as exc:
                    errores.append(f"{nivel} {nombre}: {exc}")
                    continue
                oas = _parsear_pagina(pagina)
                if not oas:
                    errores.append(f"{nivel} {nombre}: la página no entregó OA ({url})")
                    continue
                nombre_nivel = "Lengua y Literatura" if slug_nivel == "lengua-literatura" else nombre
                datos["niveles"][nivel][nombre_nivel] = {
                    "slug": slug_nivel,
                    "url": url,
                    "oas": oas,
                }
                total += len(oas)
                print(f"  {nivel:10} {nombre_nivel:42} {len(oas):3} OA")
                time.sleep(0.4)

    DESTINO.parent.mkdir(parents=True, exist_ok=True)
    DESTINO.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nGuardado: {DESTINO.relative_to(ROOT)}")
    print(f"OA totales: {total} · asignaturas/nivel: {sum(len(v) for v in datos['niveles'].values())}")
    if errores:
        print(f"Advertencias ({len(errores)}):")
        for e in errores:
            print("  -", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
