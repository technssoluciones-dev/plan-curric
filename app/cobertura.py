# -*- coding: utf-8 -*-
"""Cobertura curricular determinista: plan anual ↔ plan de unidad ↔ Bases.

Tres capas, tres fuentes distintas (nunca se comparan contra sí mismas):

    Bases MINEDUC  →  qué OA existen y a qué curso pertenecen
    Plan anual     →  qué decidió el colegio enseñar y en qué semana
    Plan de unidad →  cómo el profesor distribuyó esos OA en clases

Este módulo solo calcula y describe. No aprueba, no bloquea y no escribe en la
base: devuelve bloques de texto para que UTP decida.
"""
import re
from datetime import date, timedelta

import bases_curriculares as bases

ESTADOS = ("ok", "alerta", "info")


def _texto(valor):
    return " ".join(str(valor or "").split())


def inicio_anio_escolar(anio):
    """Primer lunes de marzo del año escolar."""
    try:
        d = date(int(anio), 3, 1)
    except (TypeError, ValueError):
        return None
    while d.weekday() != 0:
        d += timedelta(days=1)
    return d


def semana_de(fecha_iso, inicio):
    if not fecha_iso or not inicio:
        return None
    try:
        anio, mes, dia = (int(x) for x in str(fecha_iso)[:10].split("-"))
        return (date(anio, mes, dia) - inicio).days // 7 + 1
    except (TypeError, ValueError):
        return None


def _numero_unidad(nombre):
    m = re.search(r"unidad\s*(\d{1,2})", _texto(nombre), re.I)
    return int(m.group(1)) if m else None


def _plural(n, singular, plural):
    return f"{n} {singular if n == 1 else plural}"


def _bloque(titulo, estado, detalles):
    detalles = [d for d in detalles if d]
    if not detalles:
        return None
    return {"titulo": titulo, "estado": estado if estado in ESTADOS else "info",
            "detalles": detalles}


# ------------------------------------------------------------------ plan anual

def evaluar_plan_anual(datos):
    """Revisa el plan anual contra su propia estructura y contra las Bases."""
    datos = datos or {}
    unidades = datos.get("unidades") or []
    cursos = datos.get("cursos") or []
    asignatura = datos.get("asignatura") or ""
    diag = datos.get("diagnostico") or {}
    bloques = []

    # 1. Estructura
    detalles = []
    if not unidades:
        detalles.append("El documento no contiene unidades reconocibles.")
    else:
        detalles.append(f"Se reconocieron {_plural(len(unidades), 'unidad', 'unidades')}.")
        if diag.get("rango_semanas"):
            detalles.append("El plan cubre de la semana "
                            f"{diag['rango_semanas'][0]} a la {diag['rango_semanas'][1]}.")
        sin_semanas = diag.get("unidades_sin_semanas") or []
        if sin_semanas:
            detalles.append("Sin semanas asignadas: " + ", ".join(sin_semanas) + ".")
        sin_oa = diag.get("unidades_sin_oa") or []
        if sin_oa:
            detalles.append("Sin OA declarados: " + ", ".join(sin_oa) + ".")
    bloques.append(_bloque("Estructura del plan anual",
                           "alerta" if (not unidades or diag.get("unidades_sin_oa")) else "ok",
                           detalles))

    # 2. Semanas
    detalles = []
    faltantes = diag.get("semanas_sin_contenido") or []
    duplicadas = diag.get("semanas_duplicadas") or []
    if faltantes:
        detalles.append("Semanas sin contenido: " + ", ".join(str(n) for n in faltantes) + ".")
        detalles.append("Puede tratarse de recesos o de semanas sin objetivo; conviene dejarlo explícito.")
    if duplicadas:
        detalles.append("Semanas repetidas en más de una unidad: "
                        + ", ".join(str(n) for n in duplicadas) + ".")
    sin_objetivo = diag.get("semanas_sin_objetivo") or []
    if sin_objetivo:
        detalles.append("Semanas sin objetivo de clase: "
                        + ", ".join(str(n) for n in sin_objetivo) + ".")
    if not detalles:
        detalles.append("Todas las semanas del rango tienen contenido y objetivo de clase.")
    bloques.append(_bloque("Semanas y objetivos de clase",
                           "alerta" if (faltantes or duplicadas or sin_objetivo) else "ok",
                           detalles))

    # 3. OA contra las Bases y atribución de unidades a cursos
    atribucion = {}
    if bases.disponible() and cursos and asignatura:
        faltantes_bases, descripciones, compartidas = [], [], []
        exclusivos_por_unidad = {}
        for unidad in unidades:
            votos = {}
            exclusivos = {}
            bajas = []
            for oa in unidad.get("oas") or []:
                numero = oa.get("numero")
                donde = bases.cursos_que_contienen(asignatura, numero, cursos)
                if not donde:
                    faltantes_bases.append(f"OA {numero} ({unidad['nombre']})")
                    continue
                if len(donde) == 1:
                    exclusivos.setdefault(donde[0], []).append(numero)
                # El curso correcto es el que mejor calza con la descripción del plan.
                mejor_curso, mejor_cob = None, -1.0
                for curso in donde:
                    comp = bases.comparar_descripcion(asignatura, curso, numero,
                                                      oa.get("descripcion"))
                    cob = comp.get("cobertura")
                    if cob is not None and cob > mejor_cob:
                        mejor_curso, mejor_cob = curso, cob
                if mejor_curso:
                    votos[mejor_curso] = votos.get(mejor_curso, 0) + 1
                # Cobertura muy baja = el texto del plan no parece ser ese OA.
                if mejor_cob is not None and mejor_cob < 0.20:
                    bajas.append((numero, mejor_curso))
            exclusivos_por_unidad[unidad["nombre"]] = exclusivos
            if bajas:
                numeros = [n for n, _ in bajas]
                if len(numeros) == 1:
                    etiqueta = f"OA {numeros[0]}"
                    cierre = "Revisa si el número es el correcto."
                else:
                    etiqueta = ", ".join(f"OA {n}" for n in numeros[:-1]) + f" y OA {numeros[-1]}"
                    cierre = "Revisa si los números son los correctos."
                descripciones.append(
                    f"{unidad['nombre']}: el texto declarado para {etiqueta} no coincide "
                    f"con la descripción oficial. {cierre}")
            if votos:
                total = sum(votos.values())
                mejor = max(votos, key=votos.get)
                if votos[mejor] >= max(2, int(total * 0.7)):
                    atribucion[unidad["nombre"]] = mejor
                else:
                    compartidas.append(unidad["nombre"])

        detalles = []
        if faltantes_bases:
            detalles.append("Estos OA no existen en las Bases para los cursos del plan: "
                            + ", ".join(faltantes_bases) + ".")
        if descripciones:
            detalles.extend(descripciones)
        if not detalles:
            detalles.append("Todos los OA del plan existen en las Bases Curriculares "
                            f"para {', '.join(cursos)}.")
        bloques.append(_bloque("OA y Bases Curriculares",
                               "alerta" if (faltantes_bases or descripciones) else "ok",
                               detalles))

        detalles = []
        for nombre, curso in atribucion.items():
            extras = {c: nums for c, nums in (exclusivos_por_unidad.get(nombre) or {}).items()
                      if c != curso}
            if extras:
                texto = (f"{nombre}: la mayoría de sus OA corresponde a {curso}, pero incluye")
                partes = [f"OA {', '.join(str(n) for n in nums)} exclusivos de {c}"
                          for c, nums in extras.items()]
                detalles.append(texto + " " + " y ".join(partes)
                                + " (probablemente es una unidad compartida).")
            else:
                detalles.append(f"{nombre}: por el texto de sus OA, corresponde a {curso}.")
        if compartidas:
            detalles.append("Unidades que mezclan OA de más de un curso (pueden ser "
                            "compartidas): " + ", ".join(compartidas) + ".")
        if len(cursos) > 1 and atribucion:
            detalles.append("El plan cubre más de un curso: la atribución por texto es "
                            "tentativa, porque un mismo número de OA puede tener textos "
                            "distintos en cada curso.")
        if detalles:
            bloques.append(_bloque("Atribución de unidades a cursos", "info", detalles))
    else:
        bloques.append(_bloque(
            "OA y Bases Curriculares", "info",
            ["No hay Bases Curriculares cargadas para comparar esta asignatura y curso. "
             "Ejecuta `python scripts/importar_bases.py`."]))

    bloques = [b for b in bloques if b]
    alertas = sum(1 for b in bloques if b["estado"] == "alerta")
    return {
        "bloques": bloques,
        "atribucion_cursos": atribucion,
        "alertas": alertas,
        "estado": "con_observaciones" if alertas else "coherente",
        "resumen": (f"{len(unidades)} unidades · "
                    f"{diag.get('oa_total', 0)} OA declarados · "
                    f"{alertas} observación(es)"),
    }


# ------------------------------------------------------------------ unidad

def buscar_plan_anual(planes, asignatura, curso):
    """Elige el plan anual más reciente compatible con la asignatura y el curso."""
    grupo = bases.grupo_de(asignatura)
    cursos_unidad = set(bases.cursos_de(curso))
    candidatos = []
    for plan in planes or []:
        grupo_plan = bases.grupo_de(plan.get("asignatura"))
        cursos_plan = set(bases.cursos_de(plan.get("cursos")))
        if grupo and grupo_plan != grupo:
            continue
        if cursos_unidad and cursos_plan and not (cursos_unidad & cursos_plan):
            continue
        candidatos.append(plan)
    if not candidatos:
        return None
    candidatos.sort(key=lambda p: (p.get("anio") or 0, p.get("actualizado_en") or 0), reverse=True)
    return candidatos[0]


def _unidad_anual(unidades, nombre_unidad, oas_unidad):
    numero = _numero_unidad(nombre_unidad)
    if numero is not None:
        for unidad in unidades:
            if _numero_unidad(unidad.get("nombre")) == numero:
                return unidad, "número de unidad"
    # Sin número: buscar por mayor intersección de OA.
    mejor, mayor = None, 0
    for unidad in unidades:
        numeros = {o.get("numero") for o in unidad.get("oas") or []}
        comunes = len(numeros & set(oas_unidad))
        if comunes > mayor:
            mejor, mayor = unidad, comunes
    return (mejor, "OA en común") if mejor else (None, None)


def comparar_unidad(plan, anual, anio_inicio=None):
    """Compara una planificación de unidad con su plan anual.

    `anual` es el dict guardado del plan anual (con `datos` ya deserializado).
    Devuelve bloques y un estado general. Nunca lanza por datos incompletos.
    """
    plan = plan or {}
    if not anual:
        return {
            "disponible": False,
            "motivo": "No hay un plan anual cargado para esta asignatura y curso.",
            "bloques": [],
            "estado": "sin_plan_anual",
        }

    datos = anual.get("datos") or anual
    unidades = datos.get("unidades") or []
    cursos_anual = datos.get("cursos") or []
    asignatura = plan.get("asignatura") or datos.get("asignatura") or ""
    cursos_unidad = bases.cursos_de(plan.get("curso")) or bases.cursos_de(plan.get("asignatura"))
    oas_unidad = [int(x) for x in (plan.get("oa_basales") or []) if str(x).isdigit()]

    bloques = []

    # 1. Identificación: asignatura y curso
    grupo_plan = bases.grupo_de(plan.get("asignatura"))
    grupo_anual = bases.grupo_de(datos.get("asignatura"))
    detalles, estado = [], "ok"
    if grupo_plan and grupo_anual and grupo_plan != grupo_anual:
        estado = "alerta"
        detalles.append(f"La unidad es de {plan.get('asignatura')} y el plan anual de "
                        f"{datos.get('asignatura')}.")
    else:
        detalles.append(f"Asignatura coincidente: {datos.get('asignatura') or '—'}.")
    if cursos_unidad and cursos_anual:
        comunes = set(cursos_unidad) & set(cursos_anual)
        if comunes:
            detalles.append("Cursos coincidentes: " + ", ".join(sorted(comunes)) + ".")
        else:
            estado = "alerta"
            detalles.append(f"La unidad es de {', '.join(cursos_unidad)} y el plan anual cubre "
                            f"{', '.join(cursos_anual)}.")
    bloques.append(_bloque("Asignatura y curso", estado, detalles))

    # 2. Unidad del plan anual
    unidad, criterio = _unidad_anual(unidades, plan.get("nombre_unidad"), oas_unidad)
    detalles, estado = [], "ok"
    if not unidad:
        estado = "alerta"
        detalles.append("No se encontró una unidad equivalente en el plan anual.")
    else:
        detalles.append(f"Corresponde a «{unidad['nombre']}» (coincidencia por {criterio}).")
        if unidad.get("semana_inicio") and unidad.get("semana_fin"):
            detalles.append(f"El plan anual la ubica entre las semanas "
                            f"{unidad['semana_inicio']} y {unidad['semana_fin']}.")
    bloques.append(_bloque("Unidad del plan anual", estado, detalles))

    # 3. OA: unidad vs unidad anual
    if unidad:
        numeros_anual = [o.get("numero") for o in unidad.get("oas") or []]
        faltan = sorted(set(numeros_anual) - set(oas_unidad))
        sobran = sorted(set(oas_unidad) - set(numeros_anual))
        detalles, estado = [], "ok"
        detalles.append("OA de la unidad: "
                        + (", ".join(f"OA {n}" for n in oas_unidad) if oas_unidad else "ninguno declarado")
                        + ".")
        if faltan:
            estado = "alerta"
            detalles.append("El plan anual incluye OA que la unidad no declara: "
                            + ", ".join(f"OA {n}" for n in faltan) + ".")
        if sobran:
            estado = "alerta"
            detalles.append("La unidad declara OA que no están en esta unidad del plan anual: "
                            + ", ".join(f"OA {n}" for n in sobran) + ".")
        if not faltan and not sobran and oas_unidad:
            detalles.append("La unidad cubre exactamente los OA que el plan anual le asigna.")
        bloques.append(_bloque("Cobertura de OA", estado, detalles))

    # 4. Período: fechas de la unidad vs semanas del plan anual
    if unidad and unidad.get("semana_inicio"):
        inicio = anio_inicio or inicio_anio_escolar(datos.get("anio"))
        s_ini = semana_de(plan.get("fecha_inicio"), inicio)
        s_fin = semana_de(plan.get("fecha_cierre"), inicio)
        detalles, estado = [], "ok"
        if s_ini is None or s_fin is None:
            estado = "info"
            detalles.append("La unidad no declara fechas de inicio y cierre; "
                            "no se puede comparar el período.")
        else:
            a_ini, a_fin = unidad["semana_inicio"], unidad.get("semana_fin") or unidad["semana_inicio"]
            traslape = max(0, min(s_fin, a_fin) - max(s_ini, a_ini) + 1)
            detalles.append(f"La unidad se ejecuta entre las semanas {s_ini} y {s_fin}; "
                            f"el plan anual la ubica entre las semanas {a_ini} y {a_fin}.")
            if traslape:
                detalles.append(f"Se superponen {_plural(traslape, 'semana', 'semanas')}.")
            else:
                estado = "alerta"
                detalles.append("No hay semanas en común: revisa las fechas o el orden de la unidad.")
        bloques.append(_bloque("Período", estado, detalles))

    # 5. Evaluaciones
    evaluaciones = plan.get("evaluaciones") or []
    detalles, estado = [], "ok"
    if not evaluaciones:
        estado = "alerta"
        detalles.append("La unidad no declara evaluaciones.")
    else:
        sin_oa = [e for e in evaluaciones if not e.get("oa")]
        sin_proc = [e for e in evaluaciones if not _texto(e.get("procedimiento"))]
        formativas = [e for e in evaluaciones
                      if "format" in _texto(e.get("tipo")).lower()]
        detalles.append(f"Declara {_plural(len(evaluaciones), 'evaluación', 'evaluaciones')}: "
                        f"{len(evaluaciones) - len(formativas)} sumativas y {len(formativas)} formativas.")
        if sin_oa:
            estado = "alerta"
            detalles.append(f"{_plural(len(sin_oa), 'evaluación', 'evaluaciones')} sin OA indicado.")
        if sin_proc:
            estado = "alerta"
            detalles.append(f"{_plural(len(sin_proc), 'evaluación', 'evaluaciones')} sin procedimiento.")
        if not formativas:
            estado = "alerta"
            detalles.append("No se observa una instancia formativa.")
        fuera = []
        for ev in evaluaciones:
            for numero in (ev.get("oa") or []):
                if str(numero).isdigit() and int(numero) not in oas_unidad:
                    fuera.append(f"OA {numero}")
        if fuera:
            estado = "alerta"
            detalles.append("Evaluaciones que evalúan OA no declarados en la unidad: "
                            + ", ".join(sorted(set(fuera))) + ".")
    bloques.append(_bloque("Evaluaciones", estado, detalles))

    # 6. Bases: los OA de la unidad existen para su curso
    if bases.disponible() and cursos_unidad:
        detalles, estado = [], "ok"
        for numero in oas_unidad:
            donde = bases.cursos_que_contienen(asignatura, numero, cursos_unidad)
            if not donde:
                estado = "alerta"
                detalles.append(f"OA {numero} no existe en las Bases para "
                                f"{', '.join(cursos_unidad)}.")
            elif len(cursos_unidad) > 1 and len(donde) < len(cursos_unidad):
                detalles.append(f"OA {numero} corresponde solo a {', '.join(donde)}.")
        if not detalles:
            detalles.append("Todos los OA de la unidad existen en las Bases Curriculares "
                            f"para {', '.join(cursos_unidad)}.")
        bloques.append(_bloque("Bases Curriculares", estado, detalles))

    bloques = [b for b in bloques if b]
    alertas = sum(1 for b in bloques if b["estado"] == "alerta")
    if alertas:
        estado_general = "con_observaciones"
        resumen = f"Se encontraron {_plural(alertas, 'punto por revisar', 'puntos por revisar')}."
    else:
        estado_general = "coherente"
        resumen = "La unidad es coherente con el plan anual y las Bases Curriculares."

    return {
        "disponible": True,
        "plan_anual_id": anual.get("id"),
        "plan_anual": {
            "id": anual.get("id"),
            "asignatura": datos.get("asignatura"),
            "cursos": cursos_anual,
            "anio": datos.get("anio"),
        },
        "unidad_anual": ({"nombre": unidad.get("nombre"),
                          "semana_inicio": unidad.get("semana_inicio"),
                          "semana_fin": unidad.get("semana_fin")} if unidad else None),
        "estado": estado_general,
        "alertas": alertas,
        "resumen": resumen,
        "bloques": bloques,
    }
