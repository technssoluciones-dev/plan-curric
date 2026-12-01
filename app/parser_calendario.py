# -*- coding: utf-8 -*-
"""Importa calendarios mensuales de evaluaciones desde DOCX.

El formato esperado tiene un mes y un curso en el encabezado, y una tabla con
filas de días numéricos seguidas de sus contenidos. Una celda puede contener
varias asignaturas; cada línea que coincide con una asignatura conocida inicia
una evaluación nueva.
"""
import re
import unicodedata
from datetime import date
from pathlib import Path

from docx import Document

MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}

ASIGNATURAS_BASE = {
    "matematicas": "Matemáticas",
    "lenguaje": "Lenguaje",
    "lenguaje y literatura": "Lenguaje y Literatura",
    "ciencias": "Ciencias",
    "ciencias naturales": "Ciencias Naturales",
    "historia": "Historia",
    "geografia": "Geografía",
    "artes": "Artes",
    "artes visuales": "Artes Visuales",
    "musica": "Música",
    "tecnologia": "Tecnología",
    "ingles": "Inglés",
    "educacion fisica": "Educación Física",
    "ed fisica": "Educación Física",
    "filosofia": "Filosofía",
    "orientacion": "Orientación",
    "religion": "Religión",
    "simce": "Simce",
}


def _norm(texto):
    texto = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def _palabras(texto):
    return re.findall(r"[a-z0-9]+", _norm(texto))


def _limpiar_linea(texto):
    return re.sub(r"\s+", " ", str(texto or "").replace("\u00a0", " ")).strip()


def _detectar_mes(documento, nombre):
    textos = [p.text for p in documento.paragraphs]
    textos.append(nombre)
    for texto in textos:
        norm = _norm(texto)
        for mes, numero in MESES.items():
            coincidencia = re.search(rf"\b{mes}\b(?:\s*(?:de|del))?\s*(20\d{{2}})?", norm)
            if coincidencia:
                anio = int(coincidencia.group(1)) if coincidencia.group(1) else date.today().year
                return f"{anio:04d}-{numero:02d}"
    return ""


def _detectar_curso(documento, nombre):
    textos = [p.text for p in documento.paragraphs]
    textos.append(nombre)
    patron = re.compile(
        r"\b(\d{1,2})\s*(?:°|º|to|vo|do|no|ro|er)?\s*(basico|medio)\b",
        re.IGNORECASE,
    )
    for texto in textos:
        norm = _norm(texto)
        coincidencia = patron.search(norm)
        if coincidencia:
            nivel = "básico" if coincidencia.group(2) == "basico" else "medio"
            return f"{int(coincidencia.group(1))}° {nivel}"
        # Nombres como "4TO" o "3ERO" sin la palabra básico/medio.
        coincidencia = re.search(r"\b(\d{1,2})\s*(to|vo|do|no|ro|er)\b", norm)
        if coincidencia:
            return f"{int(coincidencia.group(1))}° básico"
    return ""


def _aliases(asignaturas):
    aliases = dict(ASIGNATURAS_BASE)
    for asignatura in re.split(r"[,;\n]+", str(asignaturas or "")):
        nombre = _limpiar_linea(asignatura)
        clave = " ".join(_palabras(nombre))
        if clave:
            aliases[clave] = nombre
    return sorted(aliases.items(), key=lambda item: len(item[0].split()), reverse=True)


def _coincidencia_asignatura(linea, aliases):
    palabras_linea = _palabras(linea)
    tokens = linea.split()
    for clave, nombre in aliases:
        palabras_clave = clave.split()
        if not palabras_clave:
            continue
        for inicio in range(len(palabras_linea) - len(palabras_clave) + 1):
            if palabras_linea[inicio:inicio + len(palabras_clave)] != palabras_clave:
                continue
            # Los tokens conservan tildes y signos del documento para la descripción.
            fin = min(inicio + len(palabras_clave), len(tokens))
            prefijo = " ".join(tokens[:inicio]).strip(" ,;:-")
            resto = " ".join(tokens[fin:]).strip(" ,;:-")
            return nombre, prefijo, resto
    return None


def _evaluaciones_de_celda(texto, aliases):
    lineas = [_limpiar_linea(linea) for linea in str(texto or "").splitlines() if _limpiar_linea(linea)]
    if not lineas:
        return []
    bloques = []
    actual = None
    for linea in lineas:
        coincidencia = _coincidencia_asignatura(linea, aliases)
        if coincidencia:
            if actual:
                bloques.append(actual)
            asignatura, prefijo, resto = coincidencia
            actual = {"asignatura": asignatura, "descripcion": " ".join(x for x in (prefijo, resto) if x)}
        elif actual:
            actual["descripcion"] = " ".join(x for x in (actual["descripcion"], linea) if x)
        else:
            actual = {"asignatura": linea, "descripcion": ""}
    if actual:
        bloques.append(actual)
    return [b for b in bloques if b["asignatura"]]


def _es_fila_dias(fila):
    valores = [_limpiar_linea(celda.text) for celda in fila.cells]
    presentes = [valor for valor in valores if valor]
    return bool(presentes) and all(re.fullmatch(r"\d{1,2}", valor) for valor in presentes)


def parse_calendario(path, asignaturas=""):
    """Devuelve mes, curso y evaluaciones detectadas sin tocar la base de datos."""
    path = Path(path)
    documento = Document(str(path))
    mes = _detectar_mes(documento, path.name)
    curso = _detectar_curso(documento, path.name)
    advertencias = []
    evaluaciones = []
    aliases = _aliases(asignaturas)

    if not re.fullmatch(r"\d{4}-\d{2}", mes):
        advertencias.append("No se pudo detectar el mes y año del calendario.")
        mes = ""
    if not curso:
        advertencias.append("No se pudo detectar el curso del calendario.")

    if mes:
        anio, numero_mes = (int(parte) for parte in mes.split("-"))
        for tabla in documento.tables:
            filas = tabla.rows
            for indice, fila in enumerate(filas[:-1]):
                if not _es_fila_dias(fila):
                    continue
                contenidos = filas[indice + 1].cells
                for celda_dia, celda_contenido in zip(fila.cells, contenidos):
                    dia_texto = _limpiar_linea(celda_dia.text)
                    if not dia_texto:
                        continue
                    try:
                        fecha = date(anio, numero_mes, int(dia_texto)).isoformat()
                    except ValueError:
                        advertencias.append(f"Fecha inválida ignorada: {dia_texto}/{numero_mes:02d}/{anio}.")
                        continue
                    for bloque in _evaluaciones_de_celda(celda_contenido.text, aliases):
                        evaluaciones.append({
                            "fecha": fecha,
                            "asignatura": bloque["asignatura"],
                            "descripcion": bloque["descripcion"],
                            "realizada": False,
                        })

    # Una misma evaluación puede repetirse en celdas combinadas o tablas copiadas.
    unicos = []
    vistas = set()
    for evaluacion in evaluaciones:
        clave = (evaluacion["fecha"], _norm(evaluacion["asignatura"]), _norm(evaluacion["descripcion"]))
        if clave not in vistas:
            vistas.add(clave)
            unicos.append(evaluacion)

    return {
        "mes": mes,
        "curso": curso,
        "evaluaciones": unicos,
        "advertencias": advertencias,
    }
