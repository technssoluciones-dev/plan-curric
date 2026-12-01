# -*- coding: utf-8 -*-
"""Fechas y estado de las evaluaciones del cronograma."""
from datetime import date
import hashlib
import json
import re
import unicodedata


MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}


def preparar_evaluacion(evaluacion):
    """Normaliza los campos de control de una evaluación."""
    resultado = dict(evaluacion or {})
    resultado["fecha"] = ""
    resultado["fecha_sugerida"] = ""
    resultado["realizada"] = False
    texto = " ".join(str(resultado.get(campo) or "") for campo in ("procedimiento", "instrumento", "tipo"))
    numerica = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b", texto)
    if numerica:
        dia, mes, anio = (int(valor) for valor in numerica.groups())
        if anio < 100:
            anio += 2000
        try:
            resultado["fecha_sugerida"] = date(anio, mes, dia).isoformat()
            return resultado
        except ValueError:
            pass
    coincidencia = re.search(
        r"\b(\d{1,2})\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)\s+de\s+(\d{4})\b",
        texto,
        re.IGNORECASE,
    )
    if coincidencia:
        try:
            resultado["fecha_sugerida"] = date(
                int(coincidencia.group(3)), MESES[coincidencia.group(2).lower()], int(coincidencia.group(1))
            ).isoformat()
        except ValueError:
            pass
    return resultado


def _normalizar_texto(valor):
    texto = unicodedata.normalize("NFD", str(valor or "").lower())
    return " ".join("".join(c for c in texto if unicodedata.category(c) != "Mn").split())


def _huella_evaluacion(evaluacion):
    oas = sorted({str(oa) for oa in (evaluacion.get("oa_evaluados") or [])})
    partes = [
        _normalizar_texto(evaluacion.get("tipo")),
        _normalizar_texto(evaluacion.get("instrumento")),
        _normalizar_texto(evaluacion.get("procedimiento")),
        json.dumps(oas, ensure_ascii=False),
    ]
    return "\n".join(partes)


def conservar_control_evaluaciones(anteriores, nuevas):
    """Conserva fecha y estado solo si el contenido de la evaluación no cambió."""
    por_huella = {}
    for evaluacion in anteriores or []:
        por_huella.setdefault(_huella_evaluacion(evaluacion), []).append(evaluacion)
    resultado = []
    usados = set()
    for evaluacion in nuevas or []:
        actual = preparar_evaluacion(evaluacion)
        huella = _huella_evaluacion(actual)
        candidatos = por_huella.get(huella, [])
        anterior = next(
            (item for item in candidatos if item.get("id") == actual.get("id")),
            candidatos[0] if candidatos else None,
        )
        if anterior:
            candidatos.remove(anterior)
        base = str(
            (anterior or {}).get("id") or actual.get("id")
            or ("ev-" + hashlib.sha1(huella.encode("utf-8")).hexdigest()[:12])
        )
        identificador = base
        sufijo = 2
        while identificador in usados:
            identificador = f"{base}-{sufijo}"
            sufijo += 1
        usados.add(identificador)
        actual["id"] = identificador
        if anterior:
            actual["fecha"] = anterior.get("fecha") or ""
            actual["realizada"] = bool(anterior.get("realizada"))
        resultado.append(actual)
    return resultado


def normalizar_fecha(valor):
    if isinstance(valor, date):
        return valor.isoformat()
    texto = str(valor or "").strip()
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError:
        pass
    coincidencia = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", texto)
    if not coincidencia:
        return ""
    dia, mes, anio = (int(parte) for parte in coincidencia.groups())
    if anio < 100:
        anio += 2000
    try:
        return date(anio, mes, dia).isoformat()
    except ValueError:
        return ""


def dias_restantes(fecha, hoy):
    fecha_iso = normalizar_fecha(fecha)
    if not fecha_iso:
        return None
    return (date.fromisoformat(fecha_iso) - hoy).days


def _estado_evaluacion(fecha, realizada, hoy):
    dias = dias_restantes(fecha, hoy)
    if realizada:
        return "realizada", dias
    if not fecha:
        return "sin_fecha", dias
    if dias < 0:
        return "vencida", dias
    if dias == 0:
        return "hoy", dias
    if dias <= 3:
        return "proxima", dias
    return "programada", dias


def listar_evaluaciones(planes, hoy=None):
    """Aplana las evaluaciones para el cronograma sin perder controles existentes."""
    hoy = hoy or date.today()
    if isinstance(hoy, str):
        hoy = date.fromisoformat(hoy)
    salida = []
    for plan in planes or []:
        evaluaciones = conservar_control_evaluaciones(
            plan.get("evaluaciones") or [], plan.get("evaluaciones") or []
        )
        for evaluacion in evaluaciones:
            fecha = normalizar_fecha(evaluacion.get("fecha"))
            realizada = bool(evaluacion.get("realizada"))
            estado, dias = _estado_evaluacion(fecha, realizada, hoy)
            salida.append({
                "origen": "planificacion",
                "plan_id": plan["id"],
                "planificacion": plan.get("nombre_unidad") or plan.get("archivo_nombre") or "Sin nombre",
                "estado_plan": plan.get("estado") or "",
                "curso": plan.get("curso") or "",
                "asignatura": plan.get("asignatura") or "",
                "docente": plan.get("profesor_sistema") or plan.get("docente_nombre") or "",
                "evaluacion_id": evaluacion["id"],
                "tipo": evaluacion.get("tipo") or "",
                "oa_evaluados": evaluacion.get("oa_evaluados") or [],
                "instrumento": evaluacion.get("instrumento") or "",
                "procedimiento": evaluacion.get("procedimiento") or "",
                "fecha": fecha,
                "fecha_sugerida": evaluacion.get("fecha_sugerida") or "",
                "realizada": realizada,
                "dias_restantes": dias,
                "estado": estado,
            })
    salida.sort(key=lambda item: (not bool(item["fecha"]), item["fecha"], item["plan_id"], item["evaluacion_id"]))
    return salida


def listar_evaluaciones_calendario(registros, hoy=None):
    """Aplana calendarios mensuales para combinarlos con el cronograma de planes."""
    hoy = hoy or date.today()
    if isinstance(hoy, str):
        hoy = date.fromisoformat(hoy)
    salida = []
    for registro in registros or []:
        fecha = normalizar_fecha(registro.get("fecha"))
        realizada = bool(registro.get("realizada"))
        estado, dias = _estado_evaluacion(fecha, realizada, hoy)
        descripcion = registro.get("descripcion") or ""
        salida.append({
            "origen": "calendario",
            "plan_id": None,
            "calendario_id": registro["calendario_id"],
            "planificacion": f"Calendario {registro.get('mes') or ''}".strip(),
            "estado_plan": "",
            "curso": registro.get("curso") or "",
            "asignatura": registro.get("asignatura") or "",
            "docente": registro.get("docente") or "",
            "evaluacion_id": registro["evaluacion_id"],
            "tipo": "Evaluación",
            "oa_evaluados": [],
            "instrumento": descripcion,
            "procedimiento": "",
            "descripcion": descripcion,
            "fecha": fecha,
            "fecha_sugerida": "",
            "realizada": realizada,
            "dias_restantes": dias,
            "estado": estado,
        })
    salida.sort(key=lambda item: (not bool(item["fecha"]), item["fecha"], item["calendario_id"], item["evaluacion_id"]))
    return salida
