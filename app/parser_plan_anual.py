# -*- coding: utf-8 -*-
"""
PlanCurric - Parser del Plan Anual (DOCX).

El formato observado en el colegio es una tabla semanal:

    OA priorizado por Eje | Indicadores | Objetivos transversales | Semanas | Objetivo de clase

La primera columna mezcla, en una sola celda combinada:
  - el nombre de la unidad ("UNIDAD 1 ..."),
  - los OA con su eje ("OA 6 GEOGRAFIA"),
  - la descripción de cada OA.

Cada fila siguiente repite la celda combinada y agrega una semana y su
objetivo de clase. El parser devuelve una estructura normalizada y un
diagnóstico de inconsistencias; no modifica la base de datos ni la app.

No intenta adivinar fechas: el plan anual del colegio usa semanas. La
conversión semana -> fecha se resuelve después con el calendario escolar.
"""
import re
import unicodedata
from pathlib import Path

from docx import Document

MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}

# "OA 6 GEOGRAFIA", "OA2HISTORIA", "OA 1 HISTORIA"
_OA_CABECERA = re.compile(
    r"^\s*OA\s*\.?\s*(\d{1,2})\s*([A-ZÁÉÍÓÚÑÜ][A-ZÁÉÍÓÚÑÜ\s]{0,35})\s*$"
)
_OA_CODIGO = re.compile(r"\bOA\s*\.?\s*(\d{1,2})\b", re.IGNORECASE)
_OA_INICIO = re.compile(r"^\s*OA\s*\.?\s*(\d{1,2})\s*(.*)$", re.IGNORECASE)
_OAT_CODIGO = re.compile(r"\bOAT\s*\.?\s*(\d{1,2})\b", re.IGNORECASE)
_UNIDAD = re.compile(r"^\s*UNIDAD\s+(\d+)\s*(.*)$", re.IGNORECASE)
_ANIO = re.compile(r"\b(20\d{2})\b")
_CURSO = re.compile(
    r"\b(\d{1,2})\s*(?:°|º|to|vo|do|no|ro|er)\s*(?:y\s*(\d{1,2})\s*(?:°|º|to|vo|do|no|ro|er)\s*)?(b[áa]sico|medio)\b",
    re.IGNORECASE,
)


def _norm(texto):
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").split())


def _clean(texto):
    return re.sub(r"\s+", " ", str(texto or "").replace("\u00a0", " ")).strip()


def _lineas(texto):
    return [_clean(x) for x in str(texto or "").splitlines() if _clean(x)]


def _celdas_unicas(row):
    """Devuelve el texto de cada celda, marcando las combinadas como cadena vacía."""
    salida = []
    vistos = set()
    for cell in row.cells:
        key = id(cell._tc)
        salida.append("" if key in vistos else cell.text)
        vistos.add(key)
    return salida


_ASIGNATURAS = {
    "historia geografia y ciencias sociales": "Historia, Geografía y Ciencias Sociales",
    "historia geografia ciencias sociales": "Historia, Geografía y Ciencias Sociales",
    "historia": "Historia, Geografía y Ciencias Sociales",
    "lenguaje y comunicacion": "Lenguaje y Comunicación",
    "lengua y literatura": "Lengua y Literatura",
    "lenguaje": "Lenguaje y Comunicación",
    "matematica": "Matemática",
    "ciencias naturales": "Ciencias Naturales",
    "ciencias": "Ciencias Naturales",
    "ingles": "Inglés",
    "artes visuales": "Artes Visuales",
    "artes": "Artes Visuales",
    "musica": "Música",
    "tecnologia": "Tecnología",
    "educacion fisica y salud": "Educación Física y Salud",
    "educacion fisica": "Educación Física y Salud",
}


def _asignatura_canonica(nombre):
    """Unifica mayúsculas y tildes: 'HISTORIA 3° Y 4°' -> nombre oficial."""
    nombre = _clean(nombre)
    clave = re.sub(r"[^a-z0-9ñ ]+", " ", _norm(nombre))
    clave = " ".join(clave.split())
    return _ASIGNATURAS.get(clave, nombre)


def _detectar_metadatos(parrafos):
    """Año, asignatura y cursos desde los párrafos del título."""
    titulos = [_clean(p) for p in parrafos if _clean(p)]
    anio = None
    asignatura = ""
    habilidades = ""
    cursos = []
    for texto in titulos:
        m = _ANIO.search(texto)
        if m and anio is None:
            anio = int(m.group(1))
        if _norm(texto).startswith(("escuela", "colegio", "liceo", "instituto")):
            continue  # nombre del establecimiento, no de la asignatura
        if not asignatura:
            # "HISTORIA 3° Y 4° BÁSICO" -> "HISTORIA"
            recorte = re.split(r"(?i)\bhabilidades\s*:", texto)[0]
            recorte = _CURSO.sub("", recorte).strip(" -–,")
            if recorte and _norm(recorte) not in ("plan anual",):
                asignatura = recorte
        for m in _CURSO.finditer(texto):
            primero = int(m.group(1))
            segundo = int(m.group(2)) if m.group(2) else None
            nivel = "básico" if _norm(m.group(3)) == "basico" else "medio"
            cursos.append(f"{primero}° {nivel}")
            if segundo:
                cursos.append(f"{segundo}° {nivel}")
    # Quitar "PLAN ANUAL 2026" del posible nombre de asignatura.
    asignatura = re.sub(r"(?i)^\s*plan\s+anual\s*\d{0,4}\s*", "", asignatura).strip(" -–,")
    return anio, _asignatura_canonica(asignatura), list(dict.fromkeys(cursos))


_EJES = {
    "lectura", "escritura", "comunicacion oral", "investigacion", "historia", "geografia",
    "formacion ciudadana", "ciencias sociales", "ciencias naturales", "biologia", "fisica",
    "quimica", "numeros", "algebra", "geometria", "estadistica", "probabilidad", "artes",
    "musica", "tecnologia", "comprension oral", "comprension lectora", "expresion oral",
    "expresion escrita", "expresion artistica", "apreciacion artistica", "creacion",
}


def _es_eje(linea):
    """Línea que solo nombra un eje (LECTURA, HISTORIA, ...)."""
    t = _clean(linea)
    if not t or len(t) > 48 or _OA_INICIO.match(t) or _UNIDAD.match(t):
        return False
    if _norm(t) in _EJES:
        return True
    letras = [c for c in t if c.isalpha()]
    return bool(letras) and all(c.isupper() for c in letras) and not t.endswith((".", ",", ";"))


def _parsear_oa(texto):
    """Extrae unidad y OA desde la celda 'OA priorizado por Eje'.

    Acepta los dos formatos del colegio:
        "OA 6 GEOGRAFIA" + descripción en líneas siguientes
        "LECTURA" + "OA 3 Leer en voz alta..." + descripción
    """
    unidad = ""
    oas = []
    actual = None
    eje_actual = ""
    for linea in _lineas(texto):
        m = _UNIDAD.match(linea)
        if m:
            titulo = _clean(m.group(2)).lstrip(":–- ").strip()
            unidad = _clean(f"UNIDAD {m.group(1)} {titulo}")
            continue
        m = _OA_INICIO.match(linea)
        if m:
            resto = _clean(m.group(2))
            eje = eje_actual
            if resto:
                primera = re.split(r"\s+", resto, 1)[0]
                if _norm(primera) in _EJES and (len(resto) == len(primera) or resto[len(primera)] == " "):
                    eje = primera.upper()
                    resto = resto[len(primera):].strip(" -–,:")
                elif _es_eje(resto):
                    eje = resto.upper()
                    resto = ""
            actual = {"numero": int(m.group(1)), "eje": eje.upper(), "descripcion": resto}
            oas.append(actual)
            if eje:
                eje_actual = eje.upper()
            continue
        if _es_eje(linea):
            eje_actual = linea.upper()
            continue
        if actual is not None:
            actual["descripcion"] = _clean(f"{actual['descripcion']} {linea}")
    return unidad, oas


def _parsear_oat(texto):
    """Extrae los códigos OAT y deja el texto completo como respaldo."""
    return sorted({int(m.group(1)) for m in _OAT_CODIGO.finditer(str(texto or ""))})


def parse_plan_anual(path):
    """Parsea el plan anual y devuelve unidades, semanas, OA y diagnóstico."""
    path = Path(path)
    doc = Document(str(path))
    anio, asignatura, cursos = _detectar_metadatos([p.text for p in doc.paragraphs])

    if not doc.tables:
        raise ValueError("El plan anual no contiene tablas.")
    tabla = doc.tables[0]
    filas = [_celdas_unicas(row) for row in tabla.rows]
    if not filas:
        raise ValueError("La tabla del plan anual está vacía.")

    # Encabezados reales: buscamos la fila que menciona "Semanas" y "Objetivo de clase".
    indice_encabezado = None
    for i, celdas in enumerate(filas):
        texto = _norm(" ".join(celdas))
        if "semana" in texto and ("objetivo de clase" in texto or "objetivo" in texto):
            indice_encabezado = i
            break
    if indice_encabezado is None:
        indice_encabezado = 1
    encabezado = [_clean(x) for x in filas[indice_encabezado]]

    # Metadatos de la primera fila (Asignatura / Habilidades).
    primera = " ".join(filas[0]) if filas else ""
    m_asig = re.search(r"(?i)asignatura\s*:?\s*(.+?)(?=\s*habilidades\s*:|$)", primera)
    m_hab = re.search(r"(?i)habilidades\s*:?\s*(.+)$", primera)
    if m_asig and _clean(m_asig.group(1)):
        # La fila de identificación manda sobre el título del documento.
        asignatura = _asignatura_canonica(m_asig.group(1))
    habilidades = _clean(m_hab.group(1)) if m_hab else habilidades

    unidades = {}
    orden = []
    permanentes = None
    advertencias = []

    for celdas in filas[indice_encabezado + 1:]:
        col0 = celdas[0] if celdas else ""
        if _norm(col0).startswith("objetivos permanentes"):
            permanentes = {
                "texto": _clean(col0),
                "oas": sorted({int(m.group(1)) for m in _OA_CODIGO.finditer(col0)}),
            }
            continue

        unidad, oas = _parsear_oa(col0)
        if not unidad:
            # Fila de continuación de una unidad combinada.
            unidad = orden[-1] if orden else ""
        if not unidad:
            continue

        if unidad not in unidades:
            unidades[unidad] = {
                "nombre": unidad,
                "orden": len(orden) + 1,
                "oas": oas,
                "indicadores": _clean(celdas[1]) if len(celdas) > 1 else "",
                "oat_texto": _clean(celdas[2]) if len(celdas) > 2 else "",
                "oat": _parsear_oat(celdas[2]) if len(celdas) > 2 else [],
                "semanas": [],
            }
            orden.append(unidad)
        else:
            actual = unidades[unidad]
            # La celda combinada se repite: solo completamos lo que falte.
            if not actual["indicadores"] and len(celdas) > 1:
                actual["indicadores"] = _clean(celdas[1])
            if not actual["oat_texto"] and len(celdas) > 2:
                actual["oat_texto"] = _clean(celdas[2])
                actual["oat"] = _parsear_oat(celdas[2])
            if not actual["oas"] and oas:
                actual["oas"] = oas

        semana_txt = _clean(celdas[3]) if len(celdas) > 3 else ""
        objetivo = _clean(celdas[4]) if len(celdas) > 4 else ""
        if semana_txt.isdigit():
            semana = int(semana_txt)
            existente = next((s for s in unidades[unidad]["semanas"] if s["semana"] == semana), None)
            if existente:
                if objetivo and not existente["objetivo_clase"]:
                    existente["objetivo_clase"] = objetivo
            else:
                unidades[unidad]["semanas"].append({
                    "semana": semana,
                    "objetivo_clase": objetivo,
                })
        elif objetivo and not semana_txt:
            advertencias.append(f"Objetivo sin semana en {unidad}: {objetivo[:80]}")

    # Ordenar semanas y calcular rangos.
    for u in unidades.values():
        u["semanas"].sort(key=lambda s: s["semana"])
        if u["semanas"]:
            u["semana_inicio"] = u["semanas"][0]["semana"]
            u["semana_fin"] = u["semanas"][-1]["semana"]
        else:
            u["semana_inicio"] = None
            u["semana_fin"] = None

    lista_unidades = [unidades[n] for n in orden]

    # ---------------------------------------------------------------- diagnóstico
    semanas = [s["semana"] for u in lista_unidades for s in u["semanas"]]
    rango = list(range(min(semanas), max(semanas) + 1)) if semanas else []
    faltantes = [n for n in rango if n not in semanas]

    duplicadas = sorted({n for n in semanas if semanas.count(n) > 1})
    oa_por_numero = {}
    for u in lista_unidades:
        for oa in u["oas"]:
            oa_por_numero.setdefault(oa["numero"], []).append({
                "unidad": u["nombre"],
                "eje": oa["eje"],
                "descripcion": oa["descripcion"],
                "descripcion_norm": _norm(oa["descripcion"]),
            })
    oa_repetidos = {}
    for numero, apariciones in oa_por_numero.items():
        descripciones = {a["descripcion_norm"] for a in apariciones}
        if len(apariciones) > 1 and len(descripciones) > 1:
            oa_repetidos[numero] = apariciones

    diagnostico = {
        "unidades": len(lista_unidades),
        "semanas_con_contenido": len(semanas),
        "rango_semanas": [min(semanas), max(semanas)] if semanas else [],
        "semanas_sin_contenido": faltantes,
        "semanas_duplicadas": duplicadas,
        "unidades_sin_semanas": [u["nombre"] for u in lista_unidades if not u["semanas"]],
        "unidades_sin_oa": [u["nombre"] for u in lista_unidades if not u["oas"]],
        "oa_total": sum(len(u["oas"]) for u in lista_unidades),
        "oa_unicos": len(oa_por_numero),
        "oa_repetidos": oa_repetidos,
        "semanas_sin_objetivo": [
            s["semana"] for u in lista_unidades for s in u["semanas"] if not s["objetivo_clase"]
        ],
    }

    return {
        "archivo": path.name,
        "anio": anio,
        "asignatura": asignatura,
        "cursos": cursos,
        "habilidades": habilidades,
        "encabezado": encabezado,
        "unidades": lista_unidades,
        "objetivos_permanentes": permanentes,
        "diagnostico": diagnostico,
        "advertencias": advertencias,
    }


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        print("Uso: python parser_plan_anual.py <plan_anual.docx>")
        raise SystemExit(1)
    resultado = parse_plan_anual(sys.argv[1])
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
