# -*- coding: utf-8 -*-
"""
PlanCurric - Motor de análisis automático de planificaciones.

Evalúa la planificación contra los criterios del formato oficial
("Planificación por unidad"): identificación, período, OA basales, OAT,
ruta de aprendizaje (OA por clase, objetivos, habilidades, indicadores,
adecuaciones), estrategias, materiales y evaluaciones.

Además cruza la información (IA heurística): OAs declarados vs. usados en
clases, OAs evaluados vs. basales, contenidos repetidos, cobertura de clases
y coherencia del calendario.

El análisis es SIEMPRE una recomendación: la decisión final es de UTP.
"""
import re
from datetime import date, datetime

OK, ALERTA, CRITICO, INFO = "ok", "alerta", "critico", "info"


def _iso(fecha):
    if not fecha:
        return None
    if isinstance(fecha, date):
        return fecha.isoformat()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(fecha))
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    return None


def _semanas(f1, f2):
    try:
        a = datetime.fromisoformat(f1).date()
        b = datetime.fromisoformat(f2).date()
        return max((b - a).days + 1, 0) / 7
    except Exception:
        return None


def analizar(plan: dict) -> dict:
    criterios = []

    def add(cid, titulo, estado, mensaje, puntos, max_pts, sugerencia=""):
        criterios.append({
            "id": cid, "titulo": titulo, "estado": estado, "mensaje": mensaje,
            "puntos": round(puntos, 1), "max": max_pts, "sugerencia": sugerencia,
        })

    asignatura = (plan.get("asignatura") or "").strip()
    curso = (plan.get("curso") or "").strip()
    docente = (plan.get("docente_nombre") or "").strip()
    unidad = (plan.get("nombre_unidad") or "").strip()
    fi, fc = _iso(plan.get("fecha_inicio")), _iso(plan.get("fecha_cierre"))
    clases = plan.get("cantidad_clases") or 0
    oa_basales = plan.get("oa_basales") or []
    oat = plan.get("oat") or []
    ruta = plan.get("ruta") or []
    estrategias = [e for e in (plan.get("estrategias") or []) if e]
    materiales = (plan.get("materiales") or "").strip()
    evaluaciones = plan.get("evaluaciones") or []

    # 1. Identificación ------------------------------------------------ 15
    faltantes = [n for n, v in (("Asignatura", asignatura), ("Curso", curso),
                                ("Docente", docente), ("Nombre de unidad", unidad)) if not v]
    if faltantes:
        add("identificacion", "Identificación de la planificación", CRITICO,
            "Faltan campos de identificación: " + ", ".join(faltantes) + ".",
            0, 15, "Completa: " + ", ".join(faltantes) + ".")
    else:
        add("identificacion", "Identificación de la planificación", OK,
            f"Asignatura, curso, docente y unidad registrados ({asignatura} – {curso}, {unidad}).",
            15, 15)

    # 2. Período y carga de clases -------------------------------------- 10
    msgs, pts = [], 0.0
    if not fi:
        msgs.append("falta fecha de inicio")
    if not fc:
        msgs.append("falta fecha de cierre")
    if fi and fc and fc < fi:
        msgs.append("la fecha de cierre es anterior a la de inicio")
    if clases <= 0:
        msgs.append("cantidad de clases no válida")
    sem = _semanas(fi, fc) if (fi and fc and fc >= fi) else None
    if clases > 0 and sem:
        por_semana = clases / sem
        if por_semana < 1 or por_semana > 8:
            msgs.append(f"{clases} clases en {sem:.1f} semanas ({por_semana:.1f}/semana) fuera de rango habitual (1–8 por semana)")
    if msgs:
        estado = CRITICO if ("falta fecha" in " ".join(msgs) or "anterior" in " ".join(msgs)) else ALERTA
        pts = 4 if estado == ALERTA else 0
        add("periodo", "Período de la unidad y carga de clases", estado,
            "; ".join(msgs).capitalize() + ".", pts, 10,
            "Revisa fechas de inicio/cierre y cantidad de clases declarada.")
    else:
        extra = f" (~{clases / sem:.1f} clases/semana)" if sem else ""
        add("periodo", "Período de la unidad y carga de clases", OK,
            f"Del {fi} al {fc}, {clases} clases{extra}.", 10, 10)

    # 3. OA basales ------------------------------------------------------ 10
    if not oa_basales:
        add("oa_basales", "Objetivos de Aprendizaje (OA) basales", CRITICO,
            "No se registran OA basales en el detalle curricular.", 0, 10,
            "Declara los OA de la unidad en el campo 'Objetivos basales' (solo números de OA).")
    else:
        add("oa_basales", "Objetivos de Aprendizaje (OA) basales", OK,
            f"{len(oa_basales)} OA declarados: OA {', '.join(str(o) for o in oa_basales)}.", 10, 10)

    # 4. OAT --------------------------------------------------------------- 5
    if not oat:
        add("oat", "Objetivos de Aprendizaje Transversales (OAT)", ALERTA,
            "No se registran OAT.", 2, 5,
            "El formato solicita registrar los OAT trabajados en la unidad.")
    else:
        add("oat", "Objetivos de Aprendizaje Transversales (OAT)", OK,
            f"{len(oat)} OAT declarados: OAT {', '.join(str(o) for o in oat)}.", 5, 5)

    # 5. Ruta de aprendizaje --------------------------------------------- 20
    if not ruta:
        add("ruta", "Ruta de aprendizaje (clase a clase)", CRITICO,
            "La ruta de aprendizaje no tiene clases planificadas.", 0, 20,
            "Completa la ruta de aprendizaje: una fila por clase con Eje-OA y objetivo.")
    else:
        pts, msgs, sug = 20.0, [], []
        sin_oa = [i + 1 for i, f in enumerate(ruta) if not (f.get("oa") or [])]
        sin_obj = [i + 1 for i, f in enumerate(ruta) if not (f.get("objetivo") or "").strip()]
        if sin_oa:
            pts -= min(8, 1.5 * len(sin_oa))
            msgs.append(f"{len(sin_oa)} clases sin OA asociado (filas {', '.join(map(str, sin_oa[:8]))}{'…' if len(sin_oa) > 8 else ''})")
        if sin_obj:
            pts -= min(6, 1.2 * len(sin_obj))
            msgs.append(f"{len(sin_obj)} clases sin objetivo/meta descrito")
        cobertura = len(ruta) / clases if clases else 0
        if clases and cobertura < 0.6:
            pts -= 6
            msgs.append(f"solo {len(ruta)} clases planificadas para {clases} declaradas ({cobertura:.0%})")
        if msgs:
            add("ruta", "Ruta de aprendizaje (clase a clase)", ALERTA,
                f"Ruta con {len(ruta)} clases: " + "; ".join(msgs) + ".", max(0, pts), 20,
                "Cada clase debe tener Eje-OA y objetivo de actividad.")
        else:
            add("ruta", "Ruta de aprendizaje (clase a clase)", OK,
                f"{len(ruta)} clases planificadas" + (f" ({cobertura:.0%} de las {clases} declaradas)" if clases else "")
                + ", todas con OA y objetivo.", 20, 20)

    # 6. Habilidades e indicadores --------------------------------------- 15
    con_hab = [f for f in ruta if (f.get("habilidades") or "").strip()]
    con_ind = [f for f in ruta if (f.get("indicadores") or "").strip()]
    msgs, pts = [], 0.0
    if ruta and not con_hab:
        msgs.append("ninguna clase indica habilidades")
    elif ruta and len(con_hab) < len(ruta) * 0.7:
        msgs.append(f"solo {len(con_hab)}/{len(ruta)} clases indican habilidades")
    if ruta and not con_ind:
        msgs.append("ninguna clase indica indicadores de evaluación")
    elif ruta and len(con_ind) < len(ruta) * 0.7:
        msgs.append(f"solo {len(con_ind)}/{len(ruta)} clases indican indicadores de evaluación")
    pts = 15 - (7 if ("ninguna clase indica habilidades" in msgs or "ninguna clase indica indicadores" in " ".join(msgs)) else 0) \
              - (4 if (0 < len(msgs) < 2 and "solo" in " ".join(msgs)) else 0) \
              - (2 * max(0, len(msgs) - 1))
    if msgs:
        add("habilidades_ind", "Habilidades e indicadores de evaluación por clase", ALERTA,
            "; ".join(msgs).capitalize() + ".", max(0, pts), 15,
            "El formato solicita habilidades e indicadores de evaluación en cada clase de la ruta.")
    else:
        add("habilidades_ind", "Habilidades e indicadores de evaluación por clase", OK,
            f"Habilidades en {len(con_hab)}/{len(ruta)} clases e indicadores en {len(con_ind)}/{len(ruta)}.",
            15, 15)

    # 7. Adecuaciones (DUA / inclusión) ------------------------------------ 5
    con_adec = [f for f in ruta if (f.get("adecuacion") or "").strip()]
    if not ruta:
        add("adecuaciones", "Adecuaciones curriculares (DUA)", INFO,
            "Sin ruta no se puede evaluar la adecuación.", 0, 5)
    elif not con_adec:
        add("adecuaciones", "Adecuaciones curriculares (DUA)", ALERTA,
            "Ninguna clase declara adecuaciones para estudiantes que las requieran.", 2, 5,
            "Incluye adecuaciones (DUA, NEE, evaluación diferenciada) donde corresponda.")
    else:
        add("adecuaciones", "Adecuaciones curriculares (DUA)", OK,
            f"Adecuaciones declaradas en {len(con_adec)}/{len(ruta)} clases.", 5, 5)

    # 8. Evaluaciones ------------------------------------------------------ 15
    if not evaluaciones:
        add("evaluaciones", "Plan de evaluación de la unidad", CRITICO,
            "No se registran instrumentos ni procedimientos de evaluación.", 0, 15,
            "Completa la tabla de evaluación: tipo, OA evaluados, instrumento y procedimiento.")
    else:
        pts, msgs, sug = 15.0, [], []
        sin_ins = [i + 1 for i, e in enumerate(evaluaciones) if not (e.get("instrumento") or "").strip()]
        sin_pro = [i + 1 for i, e in enumerate(evaluaciones) if not (e.get("procedimiento") or "").strip()]
        sin_oa = [i + 1 for i, e in enumerate(evaluaciones) if not (e.get("oa_evaluados") or [])]
        if sin_ins:
            pts -= 4
            msgs.append(f"{len(sin_ins)} evaluación(es) sin instrumento (fila {', '.join(map(str, sin_ins))})")
        if sin_pro:
            pts -= 3
            msgs.append(f"{len(sin_pro)} evaluación(es) sin procedimiento (fila {', '.join(map(str, sin_pro))})")
        if sin_oa:
            pts -= 3
            msgs.append(f"{len(sin_oa)} evaluación(es) sin OA evaluados declarados")
        tipos = {(e.get("tipo") or "").strip().lower() for e in evaluaciones}
        if evaluaciones and not any("formativ" in t for t in tipos):
            pts -= 3
            msgs.append("todas las evaluaciones son sumativas; no se observa evaluación formativa")
        oa_eval = {o for e in evaluaciones for o in (e.get("oa_evaluados") or [])}
        no_declarados = sorted(oa_eval - set(oa_basales)) if oa_basales else []
        if no_declarados:
            pts -= 4
            msgs.append(f"OA evaluados no declarados como basales: {', '.join('OA ' + str(o) for o in no_declarados)}")
        if msgs:
            add("evaluaciones", "Plan de evaluación de la unidad", ALERTA,
                f"{len(evaluaciones)} evaluaciones registradas: " + "; ".join(msgs) + ".",
                max(0, pts), 15, "Completa tipo, OA evaluados, instrumento y procedimiento de cada evaluación.")
        else:
            add("evaluaciones", "Plan de evaluación de la unidad", OK,
                f"{len(evaluaciones)} evaluaciones completas (instrumento, procedimiento y OA evaluados).",
                15, 15)

    # 9. Estrategias y materiales ------------------------------------------ 5
    msgs = []
    if len(estrategias) < 2:
        msgs.append("pocas estrategias didácticas seleccionadas")
    if not materiales:
        msgs.append("no se indican materiales/espacios didácticos")
    if msgs:
        add("estrategias_material", "Estrategias didácticas y materiales", ALERTA,
            "; ".join(msgs).capitalize() + ".", 2, 5,
            "Selecciona las estrategias de la unidad y detalla materiales y espacios a utilizar.")
    else:
        add("estrategias_material", "Estrategias didácticas y materiales", OK,
            f"{len(estrategias)} estrategias seleccionadas y materiales indicados.", 5, 5)

    # 10. Coherencia curricular (cruce OA ruta vs. basales) -----------------
    oa_ruta = sorted({o for f in ruta for o in (f.get("oa") or [])})
    if oa_basales and oa_ruta:
        no_declarados = sorted(set(oa_ruta) - set(oa_basales))
        if no_declarados:
            add("coherencia_oa", "Coherencia OA ruta vs. OA basales", ALERTA,
                "La ruta de aprendizaje usa OA no declarados en el detalle curricular: "
                + ", ".join(f"OA {o}" for o in no_declarados) + ".", 4, 5,
                "Declara esos OA en 'Objetivos basales' o ajusta el eje-OA de las clases.")
        else:
            add("coherencia_oa", "Coherencia OA ruta vs. OA basales", OK,
                "Todos los OA trabajados en clases están declarados como basales.", 5, 5)
    elif not oa_basales:
        add("coherencia_oa", "Coherencia OA ruta vs. OA basales", CRITICO,
            "Sin OA basales declarados no se puede verificar la coherencia.", 0, 5)
    else:
        add("coherencia_oa", "Coherencia OA ruta vs. OA basales", INFO,
            "La ruta no especifica OA por clase.", 0, 5)

    # Observaciones IA adicionales (informativas)
    sugerencias = []
    if oa_basales and oa_ruta:
        sin_usar = sorted(set(oa_basales) - set(oa_ruta))
        if sin_usar:
            sugerencias.append({
                "titulo": "OA declarados que no aparecen en ninguna clase",
                "detalle": "Los siguientes OA están en el detalle curricular pero no se observan en la ruta de aprendizaje: "
                           + ", ".join(f"OA {o}" for o in sin_usar) + ". Verifica si se trabajan de forma integrada.",
            })
    if ruta and len(ruta) >= 3:
        hab = {(f.get("habilidades") or "").strip() for f in ruta}
        if len(hab) == 1 and next(iter(hab)):
            sugerencias.append({
                "titulo": "Habilidades idénticas en todas las clases",
                "detalle": "Las habilidades se repiten literalmente en todas las filas de la ruta. "
                           "Considera variarlas según el objetivo de cada clase.",
            })
        ind = {(f.get("indicadores") or "").strip() for f in ruta}
        if len(ind) == 1 and next(iter(ind)) and len(next(iter(ind))) > 80:
            sugerencias.append({
                "titulo": "Indicadores de evaluación idénticos en todas las clases",
                "detalle": "El mismo bloque de indicadores aparece en todas las clases. "
                           "Sugiere a el/la docente seleccionar los indicadores pertinentes a cada objetivo.",
            })
    if evaluaciones and not any("formativ" in (e.get("tipo") or "").lower() for e in evaluaciones):
        sugerencias.append({
            "titulo": "Agregar evaluación formativa",
            "detalle": "La unidad solo contempla evaluaciones sumativas. Se sugiere incorporar instancias "
                       "formativas (guías, tickets de salida, observación de clases).",
        })

    # ---------------------------------------------------------------- resumen
    total = sum(c["max"] for c in criterios)
    obtenido = sum(c["puntos"] for c in criterios)
    puntaje = round(100 * obtenido / total) if total else 0
    criticos = [c for c in criterios if c["estado"] == CRITICO]
    alertas = [c for c in criterios if c["estado"] == ALERTA]

    if criticos or puntaje < 55:
        recomendacion = "solicitar_retroalimentacion"
        rec_txt = ("Solicitar retroalimentación al docente: la planificación presenta "
                   f"{len(criticos)} aspecto(s) crítico(s) y {puntaje}/100 puntos.")
    elif alertas or puntaje < 85:
        recomendacion = "ajustes_menores"
        rec_txt = (f"Aprobable con ajustes menores: {puntaje}/100 puntos, {len(alertas)} observación(es). "
                   "Se sugiere comentar las observaciones con el docente.")
    else:
        recomendacion = "aprobar"
        rec_txt = f"Cumple los criterios del formato ({puntaje}/100). Se sugiere aprobación."

    return {
        "puntaje": puntaje,
        "recomendacion": recomendacion,
        "recomendacion_txt": rec_txt,
        "criterios": criterios,
        "sugerencias": sugerencias,
        "resumen": {
            "clases_ruta": len(ruta),
            "clases_declaradas": clases,
            "oa_basales": len(oa_basales),
            "oat": len(oat),
            "evaluaciones": len(evaluaciones),
            "criticos": len(criticos),
            "alertas": len(alertas),
        },
    }


# ---------------------------------------------------------------- mensaje al docente
# El panel de UTP conserva el detalle técnico (puntajes, criterios, "filas").
# El correo al docente se escribe en lenguaje simple y por sección del documento.

_SECCIONES_DOCENTE = {
    "identificacion": "Datos de la planificación",
    "periodo": "Período y cantidad de clases",
    "oa_basales": "Objetivos de aprendizaje (OA)",
    "oat": "Objetivos transversales (OAT)",
    "ruta": "Ruta de aprendizaje",
    "habilidades_ind": "Habilidades e indicadores por clase",
    "adecuaciones": "Adecuaciones e inclusión",
    "evaluaciones": "Evaluaciones",
    "estrategias_material": "Estrategias y materiales",
    "coherencia_oa": "Coherencia de los OA",
}

_FORTALEZAS_DOCENTE = [
    ("identificacion", "los datos de la planificación están completos"),
    ("oa_basales", "los OA de la unidad están declarados"),
    ("ruta", "la ruta de aprendizaje está planificada"),
    ("evaluaciones", "el plan de evaluación está completo"),
    ("oat", "los objetivos transversales están declarados"),
    ("habilidades_ind", "las clases incluyen habilidades e indicadores"),
    ("estrategias_material", "las estrategias y materiales están indicados"),
]

_SUGERENCIAS_DOCENTE = {
    "Habilidades idénticas en todas las clases": (
        "Habilidades por clase",
        "Las mismas habilidades se repiten en todas las clases.",
        "Ajusta las habilidades de cada clase a su objetivo.",
    ),
    "Indicadores de evaluación idénticos en todas las clases": (
        "Indicadores por clase",
        "Los mismos indicadores se repiten en todas las clases.",
        "Selecciona los indicadores que correspondan al objetivo de cada clase.",
    ),
    "Agregar evaluación formativa": (
        "Evaluación formativa",
        "La unidad solo contempla evaluaciones sumativas.",
        "Agrega al menos una instancia formativa: una guía, un ticket de salida o una observación en clase.",
    ),
}

_SUGERENCIA_SECCION = {
    "Habilidades idénticas en todas las clases": "habilidades_ind",
    "Indicadores de evaluación idénticos en todas las clases": "habilidades_ind",
    "Agregar evaluación formativa": "evaluaciones",
    "OA declarados que no aparecen en ninguna clase": "ruta",
}


def _num(valor, decimales=1):
    try:
        return f"{float(valor):.{decimales}f}".replace(".", ",")
    except (TypeError, ValueError):
        return ""


def _plural(n, singular, plural):
    return f"{n} {singular if n == 1 else plural}"


_NOMBRES_PLACEHOLDER = {
    "", "por asignar", "sin asignar", "nombre del docente", "docente", "docente por asignar",
    "profesor", "profesora", "profesor(a)", "n/a", "na", "-", "--",
}


def _nombre_presentacion(nombre):
    nombre = " ".join((nombre or "").split())
    if nombre and nombre == nombre.upper():
        nombre = nombre.title()
    limpio = nombre.strip("[]() ").casefold()
    if limpio in _NOMBRES_PLACEHOLDER:
        return ""
    return nombre


def _fortalezas_docente(analisis):
    estados = {c.get("id"): c.get("estado") for c in analisis.get("criterios", [])}
    return [texto for cid, texto in _FORTALEZAS_DOCENTE if estados.get(cid) == OK]


def _detalle_docente(criterio, plan):
    """Convierte un criterio técnico en una observación clara para el docente."""
    cid = criterio.get("id")
    mensaje = (criterio.get("mensaje") or "").strip()
    sugerencia = (criterio.get("sugerencia") or "").strip()

    if cid == "periodo":
        fi, fc = _iso(plan.get("fecha_inicio")), _iso(plan.get("fecha_cierre"))
        clases = plan.get("cantidad_clases") or 0
        sem = _semanas(fi, fc) if (fi and fc and fc >= fi) else None
        if not fi or not fc:
            return ["Faltan las fechas de inicio o de cierre de la unidad.",
                    "Completa el período de la unidad y la cantidad de clases."]
        if fc < fi:
            return ["La fecha de cierre es anterior a la fecha de inicio.",
                    "Corrige las fechas para que el período de la unidad sea coherente."]
        if clases <= 0:
            return ["No se indica la cantidad de clases de la unidad.",
                    "Indica cuántas clases tendrá la unidad en el período declarado."]
        if sem:
            por_semana = clases / sem
            if por_semana < 1 or por_semana > 8:
                return [
                    f"La unidad abarca {_num(sem)} semanas y tiene {clases} clases, "
                    f"es decir, {_num(por_semana)} clases por semana.",
                    "Revisa las fechas de inicio y cierre y ajusta la cantidad de clases "
                    "para que coincidan con el período.",
                ]
        return [mensaje] if mensaje else []

    if cid == "evaluaciones":
        evs = plan.get("evaluaciones") or []
        if not evs:
            return ["No se registran evaluaciones en la unidad.",
                    "Agrega las evaluaciones con su tipo, los OA que evalúa, el instrumento y el procedimiento."]
        n = len(evs)
        sin_pro = sum(1 for e in evs if not (e.get("procedimiento") or "").strip())
        sin_ins = sum(1 for e in evs if not (e.get("instrumento") or "").strip())
        sin_oa = sum(1 for e in evs if not (e.get("oa_evaluados") or []))
        todas_sum = not any("formativ" in (e.get("tipo") or "").lower() for e in evs)
        lineas = [f"Registraste {_plural(n, 'evaluación', 'evaluaciones')}."]
        faltas = []
        if sin_pro:
            faltas.append(_plural(sin_pro, "evaluación sin procedimiento",
                                  "evaluaciones sin procedimiento"))
        if sin_ins:
            faltas.append(_plural(sin_ins, "evaluación sin instrumento",
                                  "evaluaciones sin instrumento"))
        if sin_oa:
            faltas.append(_plural(sin_oa, "evaluación sin OA indicado",
                                  "evaluaciones sin OA indicado"))
        if faltas:
            lineas.append("Falta completar: " + "; ".join(faltas) + ".")
        if todas_sum:
            lineas.append("Todas son sumativas: no se observa una instancia formativa.")
        accion = "Completa el procedimiento y los OA de cada evaluación"
        accion += (" y agrega al menos una instancia formativa (una guía, un ticket de salida "
                   "o una observación en clase)." if todas_sum else ".")
        lineas.append(accion)
        return lineas

    if cid == "identificacion":
        return [mensaje.replace("Faltan campos de identificación:", "Faltan estos datos:"),
                "Complétalos para que la planificación quede correctamente identificada."]

    if cid == "oa_basales":
        return ["No se declaran los OA que se trabajan en la unidad.",
                "Agrega los números de OA en el detalle curricular de la planificación."]

    if cid == "oat":
        return ["No se registran los objetivos de aprendizaje transversales (OAT).",
                "Indica cuáles se trabajan en la unidad."]

    if cid == "ruta":
        return [mensaje.replace("filas", "clases"),
                "Cada clase debe tener su OA y su objetivo de actividad."]

    if cid == "habilidades_ind":
        return [mensaje, "Revisa que cada clase indique sus habilidades e indicadores de evaluación."]

    if cid == "adecuaciones":
        return ["Ninguna clase declara adecuaciones para estudiantes que las requieran.",
                "Inclúyelas donde corresponda (DUA, necesidades educativas especiales "
                "o evaluación diferenciada)."]

    if cid == "estrategias_material":
        return ["Faltan estrategias didácticas o la indicación de materiales y espacios.",
                "Selecciona las estrategias de la unidad y detalla los materiales y espacios que usarás."]

    if cid == "coherencia_oa":
        return [mensaje, sugerencia or "Revisa que los OA de la ruta estén declarados en el detalle curricular."]

    return [mensaje] + ([sugerencia] if sugerencia else [])


def _bloque_sugerencia(sugerencia):
    titulo = (sugerencia.get("titulo") or "").strip()
    if titulo in _SUGERENCIAS_DOCENTE:
        _, observacion, accion = _SUGERENCIAS_DOCENTE[titulo]
        return observacion, accion
    if titulo == "OA declarados que no aparecen en ninguna clase":
        oas = re.findall(r"OA (\d+)", sugerencia.get("detalle") or "")
        if oas:
            lista = ", ".join(f"OA {o}" for o in oas)
            return (f"Los {lista} están declarados, pero no aparecen en ninguna clase.",
                    "Verifica si se trabajan de forma integrada o agrégalos a la ruta.")
    return "", ""


def bloques_retroalimentacion(analisis, plan=None):
    """Agrupa las observaciones por sección del documento, sin lenguaje técnico."""
    plan = plan or {}
    bloques = []
    for c in analisis.get("criterios", []):
        if c.get("estado") not in (ALERTA, CRITICO):
            continue
        titulo = _SECCIONES_DOCENTE.get(c.get("id"), c.get("titulo") or "Revisión")
        lineas = _detalle_docente(c, plan)
        if lineas:
            bloques.append({"titulo": titulo, "lineas": lineas,
                            "tipo": "necesario", "seccion": c.get("id")})

    for s in analisis.get("sugerencias", []):
        observacion, accion = _bloque_sugerencia(s)
        if not observacion and not accion:
            continue
        seccion = _SUGERENCIA_SECCION.get((s.get("titulo") or "").strip())
        existente = next((b for b in bloques if b["seccion"] == seccion), None)
        if existente:
            if seccion == "evaluaciones" and any("formativa" in l.lower() for l in existente["lineas"]):
                continue
            for linea in (observacion, accion):
                if linea and linea not in existente["lineas"]:
                    existente["lineas"].append(linea)
            continue
        titulo = (s.get("titulo") or "").strip()
        if titulo in _SUGERENCIAS_DOCENTE:
            titulo = _SUGERENCIAS_DOCENTE[titulo][0]
        bloques.append({"titulo": titulo, "lineas": [x for x in (observacion, accion) if x],
                        "tipo": "recomendado", "seccion": seccion})
    return bloques


def lineas_bloques(bloques):
    """Devuelve los bloques ya formateados como líneas de texto."""
    lineas = []
    necesarios = [b for b in bloques if b["tipo"] == "necesario"]
    recomendados = [b for b in bloques if b["tipo"] == "recomendado"]
    if necesarios:
        lineas.append("Para aprobarla, revisa estos puntos:")
        for i, b in enumerate(necesarios, 1):
            lineas.append(f"{i}. {b['titulo']}")
            lineas.extend(f"   {l}" for l in b["lineas"])
    if recomendados:
        if lineas:
            lineas.append("")
        lineas.append("Además, te sugerimos (opcional):")
        for b in recomendados:
            lineas.append(f"- {b['titulo']}: {' '.join(b['lineas'])}")
    return lineas


def texto_retroalimentacion(analisis: dict, plan: dict = None) -> str:
    """Mensaje claro para el docente: qué revisar y en qué sección del documento."""
    plan = plan or {}
    nombre = _nombre_presentacion(plan.get("docente_nombre"))
    unidad = (plan.get("nombre_unidad") or "").strip()
    asignatura = (plan.get("asignatura") or "").strip()
    curso = (plan.get("curso") or "").strip()

    lineas = [f"Estimado/a {nombre}:" if nombre else "Estimado/a docente:", ""]
    intro = "Recibimos tu planificación"
    if unidad:
        intro += f' "{unidad}"'
    detalle = ", ".join(x for x in (asignatura, curso) if x)
    if detalle:
        intro += f" ({detalle})"
    lineas.append(intro + ".")

    fortalezas = _fortalezas_docente(analisis)
    if fortalezas:
        hay_criticos = any(c.get("estado") == CRITICO for c in analisis.get("criterios", []))
        prefijo = "Hay avances" if hay_criticos else "Está bien encaminada"
        lineas += ["", f"{prefijo}: " + " y ".join(fortalezas[:2]) + "."]

    bloques = bloques_retroalimentacion(analisis, plan)
    if bloques:
        lineas += [""] + lineas_bloques(bloques)
    else:
        lineas += ["", "No detectamos ajustes pendientes."]

    lineas += ["", "Cuando tengas estos ajustes, vuelve a subir la planificación y la revisamos.",
               "Si algo no queda claro, responde este correo y lo vemos juntos."]
    return "\n".join(lineas)
