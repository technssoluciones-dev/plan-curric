# -*- coding: utf-8 -*-
"""
PlanCurric - Parser de planificaciones.

Docx: lee la tabla oficial "Planificación por unidad" y extrae todos los campos
(asignatura, curso, docente, unidad, fechas, clases, OA basales, OAT, ruta de
aprendizaje por clase, estrategias, materiales y evaluaciones).

Pdf: extracción best-effort de texto (streams zlib + operadores de texto) y
heurísticas con expresiones regulares para precargar campos que luego pueden
editarse desde la interfaz.
"""
import re
import unicodedata
from datetime import date

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from cronograma import preparar_evaluacion

MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}


def _norm(texto: str) -> str:
    """minúsculas sin tildes para comparación."""
    t = unicodedata.normalize("NFD", (texto or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _clean(texto: str) -> str:
    return re.sub(r"[ \t]+", " ", (texto or "").replace("\u00a0", " ")).strip()


def _limpiar(texto: str) -> str:
    """Colapsa saltos múltiples y elimina bloques repetidos (plantilla pegada varias veces)."""
    t = (texto or "").replace("\u00a0", " ")
    t = re.sub(r"\n{2,}", "\n", t)
    t = re.sub(r"[ \t]+", " ", t).strip()
    # eliminar repeticiones del mismo bloque (ej: adecuación pegada varias veces)
    for _ in range(5):
        if len(t) > 240:
            semilla = t[:120]
            segunda = t.find(semilla, 120)
            if segunda > 0:
                t = t[:segunda].strip(" \n,;")
                continue
        break
    return t.strip()


def _extraer_oas(texto: str, prefijo="OA"):
    nums = []
    for m in re.finditer(rf"\b{prefijo}\s*\.?\s*n?[°º]?\s*(\d{{1,2}})", texto or "", re.IGNORECASE):
        n = int(m.group(1))
        if 0 < n < 100 and n not in nums:
            nums.append(n)
    return sorted(nums)


def _parsear_fecha(texto: str):
    """Devuelve (iso o None, texto original limpio)."""
    t = _clean(texto)
    if not t:
        return None, ""
    tn = _norm(t)
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b", tn)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        y = y if y > 99 else 2000 + y
        try:
            return date(y, mo, d).isoformat(), t
        except ValueError:
            pass
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", tn)
    if m:
        try:
            return date(*[int(x) for x in m.groups()]).isoformat(), t
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})\s*(?:de|del)?\s*([a-z]+)(?:\s*(?:de|del)\s*(\d{4}))?", tn)
    if m and m.group(2) in MESES:
        y = int(m.group(3)) if m.group(3) else date.today().year
        try:
            return date(y, MESES[m.group(2)], int(m.group(1))).isoformat(), t
        except ValueError:
            pass
    return None, t


def _uniq_groups(row):
    """Grupos de celdas combinadas de una fila: [(col_inicio, col_fin, texto)]."""
    cells = row.cells
    groups = []
    seen = {}
    for idx, cell in enumerate(cells):
        key = id(cell._tc)
        if key in seen:
            seen[key][1] = idx + 1
        else:
            rec = [idx, idx + 1, cell.text]
            seen[key] = rec
            groups.append(rec)
    return [tuple(g) for g in groups]


def _texto_fila(row):
    return " ".join(g[2] for g in _uniq_groups(row))


def _mapear_con_encabezado(row, encabezado):
    """Toma grupos de la fila y los mapea a las columnas del encabezado por rango."""
    grupos = _uniq_groups(row)
    out = {}
    for hstart, hend, hname in encabezado:
        val = ""
        for gstart, gend, gtext in grupos:
            if hstart <= gstart < max(hend, hstart + 1):
                val = gtext
                break
        out[_norm(hname)] = val
    return out


def _clave(mapa, *prefijos):
    for k in mapa:
        for p in prefijos:
            if k.startswith(p):
                return mapa[k]
    return ""


def _clasificar_fila(tn: str):
    """Etiqueta de sección según el texto normalizado de la fila (filas de encabezado)."""
    if "objetivos basales" in tn:
        return "oa_basales"
    if ("transversal" in tn and "oat" in tn) or "aprendizajes transversales" in tn:
        return "oat"
    if "ruta de aprendizaje" in tn:
        return "inicio_ruta"
    if tn.startswith("eje") and ("objetivo o meta" in tn or "meta de la clase" in tn):
        return "encabezado_ruta"
    if "estrateg" in tn and ("didactic" in tn or "metodolog" in tn or "seleccionar" in tn):
        return "estrategias"
    if tn.startswith("material") and ("espacio" in tn or "utilizar" in tn):
        return "materiales"
    if "seleccionar tipo de evaluacion" in tn or ("evaluacion" in tn and "detallar" in tn):
        return "inicio_eval"
    if "tipo de evaluacion" in tn and "instrumento" in tn:
        return "encabezado_eval"
    return None


_ES_LABEL = (
    ("asignatura", "asignatura_curso"), ("docente", "docente"), ("nombre de unidad", "unidad"),
    ("fecha de inicio", "fecha_inicio"), ("fecha de cierre", "fecha_cierre"),
    ("cantidad de clases", "clases"),
)


def _separar_asignatura_curso(valor):
    v = _clean(valor)
    m = re.search(r"(\d+\s*[°º]?\s*[yY]\s*\d+\s*[°º]?\s*(?:b[áa]sico|medio)[^\-–]*)", v, re.IGNORECASE)
    if m:
        curso = _clean(m.group(1))
        asign = _clean(v.replace(m.group(1), " ").strip(" -–,"))
        return asign or curso, curso
    if re.search(r"\d+\s*[°º]?\s*$", v) and len(v.split()) <= 6:
        partes = v.rsplit(" ", 1)
        return _clean(partes[0]), _clean(partes[1])
    return v, ""


def parse_docx(path):
    """Parsea la planificación oficial .docx y devuelve un diccionario estructurado."""
    doc = Document(str(path))
    datos = {
        "asignatura": "", "curso": "", "docente_nombre": "", "nombre_unidad": "",
        "fecha_inicio": "", "fecha_cierre": "", "cantidad_clases": None,
        "oa_basales": [], "oat": [], "ruta": [], "estrategias": [], "materiales": "",
        "evaluaciones": [],
    }
    titulo = ""
    for p in doc.paragraphs:
        t = _clean(p.text)
        if t:
            titulo = t
            break

    encabezado_ruta = None
    encabezado_eval = None
    seccion = "identificacion"
    es_header = {"eje oa", "eje-oa", "oa", "oa eje"}

    for tabla in doc.tables:
        for row in tabla.rows:
            grupos = _uniq_groups(row)
            if not grupos:
                continue
            txf_norm = _norm(" ".join(g[2] for g in grupos))

            # --- filas de identificación (labels a la izquierda; puede haber varios por fila) ---
            es_id = False
            for g in grupos:
                tn_g = _norm(g[2])
                for prefijo, clave in _ES_LABEL:
                    if tn_g.startswith(prefijo):
                        es_id = True
                        val = ""
                        for gg in grupos:
                            # valor = primer grupo posterior con texto que no sea otro label
                            if gg[0] > g[1] - 1 and gg is not g and _clean(gg[2]) \
                                    and not _norm(gg[2]).startswith(tuple(p for p, _ in _ES_LABEL)):
                                val = gg[2]
                                break
                        if not val:
                            # el valor puede estar en el mismo grupo: "Docente: Pedro"
                            val = re.sub(rf"(?i)^\s*{prefijo}\s*:?\s*", "", g[2])
                        if clave == "asignatura_curso":
                            datos["asignatura"], datos["curso"] = _separar_asignatura_curso(val)
                        elif clave == "docente":
                            datos["docente_nombre"] = _limpiar(re.sub(r"(?i)^\s*docente\s*:?\s*", "", val))
                        elif clave == "unidad":
                            datos["nombre_unidad"] = _limpiar(re.sub(r"(?i)^\s*nombre de unidad\s*:?\s*", "", val))
                        elif clave == "fecha_inicio":
                            iso, raw = _parsear_fecha(val)
                            datos["fecha_inicio"] = iso or _limpiar(raw)
                        elif clave == "fecha_cierre":
                            iso, raw = _parsear_fecha(val)
                            datos["fecha_cierre"] = iso or _limpiar(raw)
                        elif clave == "clases":
                            m = re.search(r"(\d{1,3})", val)
                            if m:
                                datos["cantidad_clases"] = int(m.group(1))
                        break
                if tn_g and any(tn_g.startswith(p) for p, _ in _ES_LABEL):
                    es_id = True
            if es_id:
                continue

            marca = _clasificar_fila(txf_norm)

            # filas de ruta NO se re-clasifican: evita falsos positivos con
            # palabras como "estrategias" dentro del texto de un objetivo.
            if seccion == "ruta" and marca is None:
                pass
            elif marca == "oa_basales":
                texto = " ".join(g[2] for g in grupos[1:] if g[2])
                datos["oa_basales"] = _extraer_oas(texto)
                seccion = "detalle"
                continue
            elif marca == "oat":
                texto = " ".join(g[2] for g in grupos[1:] if g[2])
                datos["oat"] = _extraer_oas(texto, "OAT")
                seccion = "detalle"
                continue
            elif marca == "inicio_ruta":
                seccion = "ruta"
                continue
            elif marca == "encabezado_ruta":
                encabezado_ruta = _uniq_groups(row)
                seccion = "ruta"
                continue
            elif marca == "estrategias":
                seccion = "estrategias"
                continue
            elif marca == "materiales":
                seccion = "materiales"
                continue
            elif marca == "inicio_eval":
                seccion = "evaluaciones"
                continue
            elif marca == "encabezado_eval":
                encabezado_eval = _uniq_groups(row)
                seccion = "evaluaciones"
                continue

            # --- contenido según sección ---
            if seccion == "ruta":
                oa_txt = _clean(grupos[0][2]) if grupos else ""
                oas = _extraer_oas(oa_txt)
                hay_contenido = any(_clean(g[2]) for g in grupos[1:])
                if (oas or hay_contenido) and _norm(oa_txt) not in es_header:
                    if encabezado_ruta:
                        mapa = _mapear_con_encabezado(row, encabezado_ruta)
                        fila = {
                            "oa": oas,
                            "oa_texto": oa_txt,
                            "objetivo": _limpiar(_clave(mapa, "objetivo", "meta de la clase")),
                            "adecuacion": _limpiar(_clave(mapa, "adecuacion")),
                            "habilidades": _limpiar(_clave(mapa, "habilidad")),
                            "indicadores": _limpiar(_clave(mapa, "indicador")),
                            "paginas": _limpiar(_clave(mapa, "rango", "pagina")),
                        }
                    else:
                        vals = [g[2] for g in grupos]
                        fila = {
                            "oa": oas, "oa_texto": oa_txt, "objetivo": _limpiar(vals[1]) if len(vals) > 1 else "",
                            "adecuacion": _limpiar(vals[2]) if len(vals) > 2 else "",
                            "habilidades": _limpiar(vals[3]) if len(vals) > 3 else "",
                            "indicadores": _limpiar(vals[4]) if len(vals) > 4 else "",
                            "paginas": _limpiar(vals[5]) if len(vals) > 5 else "",
                        }
                    if fila["objetivo"] or fila["habilidades"] or fila["indicadores"] or oas:
                        datos["ruta"].append(fila)
            elif seccion == "estrategias":
                for g in grupos:
                    for linea in g[2].split("\n"):
                        l = _clean(linea)
                        if l and not _clasificar_fila(_norm(l)):
                            datos["estrategias"].append(l)
            elif seccion == "materiales":
                for g in grupos:
                    if g[2]:
                        datos["materiales"] += (", " if datos["materiales"] else "") + g[2].replace("\n", ", ")
            elif seccion == "evaluaciones":
                if encabezado_eval:
                    mapa = _mapear_con_encabezado(row, encabezado_eval)
                    ev = {
                        "tipo": _clean(_clave(mapa, "tipo")),
                        "oa_evaluados": _extraer_oas(_clave(mapa, "oa evaluados", "oa")),
                        "instrumento": _limpiar(_clave(mapa, "instrumento")),
                        "procedimiento": _limpiar(_clave(mapa, "procedimiento")),
                    }
                else:
                    vals = [g[2] for g in grupos]
                    ev = {
                        "tipo": _clean(vals[0]) if vals else "",
                        "oa_evaluados": _extraer_oas(vals[1] if len(vals) > 1 else ""),
                        "instrumento": _limpiar(vals[2]) if len(vals) > 2 else "",
                        "procedimiento": _limpiar(vals[3]) if len(vals) > 3 else "",
                    }
                if any([ev["tipo"], ev["oa_evaluados"], ev["instrumento"], ev["procedimiento"]]):
                    if not _norm(ev["tipo"]).startswith("tipo de evaluacion"):
                        datos["evaluaciones"].append(ev)

    datos["estrategias"] = [e for e in dict.fromkeys(datos["estrategias"]) if len(e) > 2]
    datos["materiales"] = _limpiar(datos["materiales"].replace("\n", ", "))
    datos["titulo"] = titulo
    if not datos["nombre_unidad"] and titulo:
        m = re.search(r"unidad\s*(\d+)", _norm(titulo))
        if m:
            datos["nombre_unidad"] = f"Unidad {m.group(1)}"
    if datos["curso"] and not datos["asignatura"]:
        datos["asignatura"] = datos["curso"]
    datos["evaluaciones"] = [preparar_evaluacion(evaluacion) for evaluacion in datos["evaluaciones"]]
    return datos


# ------------------------------------------------------------------ PDF

def extraer_texto_pdf(path):
    """Extracción best-effort de texto de un PDF (streams zlib + operadores Tj/TJ)."""
    import zlib

    raw = open(path, "rb").read()
    textos = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.DOTALL):
        bloque = m.group(1)
        try:
            bloque = zlib.decompress(bloque)
        except Exception:
            pass
        for tm in re.finditer(rb"\((?:[^()\\]|\\.)*\)|\[((?:[^\[\]\\]|\\.)*)\]\s*TJ", bloque, re.DOTALL):
            frag = tm.group(0)
            partes = re.findall(rb"\(((?:[^()\\]|\\.)*)\)", frag)
            texto = b"".join(partes).decode("latin-1", "ignore")
            texto = re.sub(r"\\([()\\])", r"\1", texto)
            if texto.strip():
                textos.append(texto)
    return "\n".join(textos)


def parse_pdf(path):
    """Precarga campos desde el texto de un PDF (importación asistida)."""
    texto = extraer_texto_pdf(path)
    tn = _norm(texto)
    datos = {
        "asignatura": "", "curso": "", "docente_nombre": "", "nombre_unidad": "",
        "fecha_inicio": "", "fecha_cierre": "", "cantidad_clases": None,
        "oa_basales": [], "oat": [], "ruta": [], "estrategias": [], "materiales": "",
        "evaluaciones": [],
    }
    m = re.search(r"asignatura[^a-z0-9]{0,5}([a-z][^\n]{3,80}?)(?:\s*curso|\s*docente|$)", tn)
    if m:
        datos["asignatura"] = _clean(m.group(1)).title()
    m = re.search(r"(?:\d{1,2}\s*[°º]?\s*[ye]\s*\d{1,2}\s*[°º]?\s*basico)", tn)
    if m:
        datos["curso"] = _clean(m.group(0))
    m = re.search(r"docente[s]?\s*[:\s]*([A-ZÁÉÍÓÚÑ][^\n]{3,60})", texto)
    if m:
        datos["docente_nombre"] = _clean(m.group(1))
    m = re.search(r"unidad\s*(\d+)", tn)
    if m:
        datos["nombre_unidad"] = f"Unidad {m.group(1)}"
    m = re.search(r"fecha de inicio\s*:?\s*([^\n]{0,40})", tn)
    if m:
        iso, raw = _parsear_fecha(m.group(1))
        datos["fecha_inicio"] = iso or _limpiar(raw)
    m = re.search(r"fecha de cierre\s*:?\s*([^\n]{0,40})", tn)
    if m:
        iso, raw = _parsear_fecha(m.group(1))
        datos["fecha_cierre"] = iso or _limpiar(raw)
    m = re.search(r"cantidad de clases\s*:?\s*(\d{1,3})", tn)
    if m:
        datos["cantidad_clases"] = int(m.group(1))
    m = re.search(r"objetivos basales(.{0,300})", tn)
    if m:
        datos["oa_basales"] = _extraer_oas(m.group(1))
    m = re.search(r"transversales(.{0,200})", tn)
    if m:
        datos["oat"] = _extraer_oas(m.group(1), "OAT")
    for m in re.finditer(
        r"\bOA\s*\.?\s*(\d{1,2})\b(.{10,220}?)(?=\bOA\s*\.?\s*\d{1,2}\b|estrateg|evaluacion|$)", tn, re.DOTALL
    ):
        objetivo = _clean(m.group(2))
        if len(objetivo) > 15:
            datos["ruta"].append({"oa": [int(m.group(1))], "oa_texto": f"OA {m.group(1)}",
                                  "objetivo": objetivo[:220], "adecuacion": "", "habilidades": "",
                                  "indicadores": "", "paginas": ""})
    datos["titulo"] = ""
    return datos


def parsear_archivo(path, tipo):
    if tipo == "docx":
        return parse_docx(path)
    return parse_pdf(path)
