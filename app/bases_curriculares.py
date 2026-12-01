# -*- coding: utf-8 -*-
"""Catálogo local de las Bases Curriculares del MINEDUC.

Los datos provienen de https://www.curriculumnacional.cl y se generan con
`scripts/importar_bases.py`. Este módulo no descarga nada: solo lee el catálogo
y responde preguntas deterministas sobre OA, cursos y asignaturas.

Identidad de un OA: (curso, asignatura, número). La descripción oficial se usa
para comparar, nunca para decidir por sí sola.
"""
import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOGO_PATH = ROOT / "data" / "bases_curriculares" / "bases.json"

_cache = {"mtime": None, "datos": None}

_CURSO_RE = re.compile(r"(\d{1,2})\s*(?:°|º)")

# Grupos de sinónimos: un mismo grupo puede llamarse distinto según el nivel.
GRUPOS = {
    "lenguaje": ["lenguaje y comunicacion", "lengua y literatura", "lenguaje", "lengua",
                 "lengua y comunicacion"],
    "historia": ["historia geografia y ciencias sociales", "historia, geografia y ciencias sociales",
                 "historia", "ciencias sociales"],
    "matematica": ["matematica"],
    "ciencias": ["ciencias naturales", "ciencias"],
    "ingles": ["ingles"],
    "artes": ["artes visuales", "artes"],
    "musica": ["musica"],
    "tecnologia": ["tecnologia"],
    "edfisica": ["educacion fisica y salud", "educacion fisica", "ed fisica", "edfisica"],
}


def normalizar(texto):
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^a-z0-9ñ ]+", " ", t)
    return " ".join(t.split())


def cursos_de(texto):
    """'1° Y 2° BÁSICO' -> ['1° básico', '2° básico']."""
    numeros = []
    for m in _CURSO_RE.finditer(str(texto or "")):
        n = int(m.group(1))
        if 1 <= n <= 12 and n not in numeros:
            numeros.append(n)
    return [f"{n}° básico" for n in numeros]


def grupo_de(nombre):
    clave = normalizar(nombre)
    for grupo, alias in GRUPOS.items():
        for a in alias:
            if clave == a or clave.startswith(a + " ") or f" {a} " in f" {clave} ":
                return grupo
    return None


def _cargar():
    try:
        mtime = CATALOGO_PATH.stat().st_mtime
    except OSError:
        return None
    if _cache["mtime"] != mtime:
        try:
            _cache["datos"] = json.loads(CATALOGO_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _cache["datos"] = None
        _cache["mtime"] = mtime
    return _cache["datos"]


def disponible():
    return bool(_cargar() and _cargar().get("niveles"))


def version():
    datos = _cargar() or {}
    return {
        "disponible": disponible(),
        "fuente": datos.get("fuente", ""),
        "generado_en": datos.get("generado_en", ""),
        "asignaturas": sum(len(v) for v in (datos.get("niveles") or {}).values()),
        "oa": sum(len(a.get("oas") or []) for v in (datos.get("niveles") or {}).values()
                  for a in v.values()),
    }


def buscar(asignatura, curso):
    """Devuelve {curso, asignatura, oas, url} o None si no está en el catálogo."""
    datos = _cargar()
    if not datos:
        return None
    nivel = datos.get("niveles", {}).get(_curso_basico(curso))
    if not nivel:
        return None
    grupo = grupo_de(asignatura)
    for nombre, info in nivel.items():
        if normalizar(nombre) == normalizar(asignatura) or (grupo and grupo_de(nombre) == grupo):
            return {"curso": _curso_basico(curso), "asignatura": nombre, **info}
    return None


def _curso_basico(curso):
    cursos = cursos_de(curso)
    return cursos[0] if cursos else normalizar(curso).title()


def oas(asignatura, curso):
    encontrado = buscar(asignatura, curso)
    return (encontrado or {}).get("oas") or []


def oa(asignatura, curso, numero):
    for item in oas(asignatura, curso):
        if item.get("numero") == int(numero):
            return item
    return None


def existe(asignatura, curso, numero):
    return oa(asignatura, curso, numero) is not None


def similitud(a, b):
    return round(SequenceMatcher(None, normalizar(a), normalizar(b)).ratio(), 3)


_STOPWORDS = {
    "de", "la", "el", "los", "las", "un", "una", "y", "o", "en", "que", "para", "por",
    "con", "del", "al", "se", "su", "sus", "como", "mas", "menos", "entre", "desde",
    "hasta", "sobre", "este", "esta", "estos", "estas", "es", "son", "ser", "han",
    "ha", "lo", "le", "les", "ni", "pero", "sino", "tambien", "cuando", "donde",
    "mientras", "cada", "otro", "otra", "otros", "otras", "sus", "mediante", "usando",
}


def palabras_clave(texto):
    return {p for p in normalizar(texto).split() if len(p) > 2 and p not in _STOPWORDS}


def cobertura_texto(resumen, oficial):
    """Proporción de palabras del resumen que aparecen en el texto oficial.

    Sirve para distinguir un OA resumido (cobertura alta) de un OA que no
    corresponde a ese número (cobertura baja). No es una nota.
    """
    propias = palabras_clave(resumen)
    if not propias:
        return 0.0
    return round(len(propias & palabras_clave(oficial)) / len(propias), 3)


def comparar_descripcion(asignatura, curso, numero, descripcion):
    """Devuelve el OA oficial, la similitud de texto y la cobertura léxica."""
    oficial = oa(asignatura, curso, numero)
    if not oficial:
        return {"oficial": None, "similitud": None, "cobertura": None}
    return {
        "oficial": oficial,
        "similitud": similitud(descripcion, oficial["descripcion"]),
        "cobertura": cobertura_texto(descripcion, oficial["descripcion"]),
    }


def cursos_que_contienen(asignatura, numero, cursos):
    """De una lista de cursos, cuáles tienen ese número de OA en la asignatura."""
    return [c for c in cursos if existe(asignatura, c, numero)]


def resumen_catalogo():
    datos = _cargar() or {}
    salida = []
    for nivel, asignaturas in (datos.get("niveles") or {}).items():
        for nombre, info in asignaturas.items():
            salida.append({
                "curso": nivel,
                "asignatura": nombre,
                "oa": len(info.get("oas") or []),
                "url": info.get("url", ""),
            })
    return salida
