# -*- coding: utf-8 -*-
"""Alertas de evaluaciones próximas para el equipo UTP."""
from datetime import date
import threading
import time
import traceback

import cronograma
import db
import emails

INTERVALO_VERIFICACION = 6 * 60 * 60
UMBRALES_ALERTA = (0, 1, 2, 3)


def verificar_alertas(hoy=None):
    """Envía una alerta por evaluación, fecha y umbral; nunca repite una clave ya registrada."""
    hoy = hoy or date.today()
    if isinstance(hoy, str):
        hoy = date.fromisoformat(hoy)
    planes = db.listar_planificaciones()
    calendarios = db.listar_evaluaciones_calendario()
    evaluaciones = cronograma.listar_evaluaciones(planes, hoy)
    evaluaciones += cronograma.listar_evaluaciones_calendario(calendarios, hoy)
    evaluaciones.sort(key=lambda item: (
        not bool(item["fecha"]), item["fecha"],
        item.get("plan_id") or 0, item.get("calendario_id") or 0, item["evaluacion_id"]
    ))
    destinatarios = [usuario for usuario in db.listar_usuarios() if usuario["rol"] == "utp"]
    resultado = {"revisadas": len(evaluaciones), "alertas": 0, "destinos": 0, "errores": 0}
    if not destinatarios:
        return resultado

    for evaluacion in evaluaciones:
        dias = evaluacion.get("dias_restantes")
        if evaluacion.get("realizada") or dias not in UMBRALES_ALERTA:
            continue
        fecha = evaluacion["fecha"]
        origen_id = evaluacion.get("plan_id") or evaluacion.get("calendario_id")
        clave = f"{evaluacion['origen']}:{origen_id}:{evaluacion['evaluacion_id']}:{fecha}:{dias}"
        if evaluacion["origen"] == "calendario":
            reservada = db.reservar_alerta_calendario(
                clave, evaluacion["calendario_id"], evaluacion["evaluacion_id"], fecha, dias
            )
        else:
            reservada = db.reservar_alerta_evaluacion(
                clave, evaluacion["plan_id"], evaluacion["evaluacion_id"], fecha, dias
            )
        if not reservada:
            continue

        def liberar_reserva():
            if evaluacion["origen"] == "calendario":
                db.liberar_alerta_calendario(clave)
            else:
                db.liberar_alerta_evaluacion(clave)

        try:
            if dias == 0:
                plazo = "La evaluación corresponde a hoy."
            elif dias == 1:
                plazo = "Falta 1 día para la evaluación."
            else:
                plazo = f"Faltan {dias} días para la evaluación."
            asunto = f"PlanCurric: evaluación de {evaluacion['asignatura'] or 'la unidad'} el {fecha}"
            cuerpo = (
                f"{plazo}\n\n"
                f"Curso: {evaluacion['curso'] or '—'}\n"
                f"Asignatura: {evaluacion['asignatura'] or '—'}\n"
                f"Docente: {evaluacion['docente'] or '—'}\n"
                f"Planificación: {evaluacion['planificacion']}\n"
                f"Evaluación: {evaluacion['tipo'] or '—'} — {evaluacion['instrumento'] or '—'}\n"
                f"Fecha: {fecha}\n\n"
                "Revisa el cronograma en PlanCurric para confirmar el estado de la evaluación.\n\n"
                "Equipo Técnico Pedagógico (UTP)"
            )
            hubo_error = False
            for destinatario in destinatarios:
                nid = db.registrar_notificacion(
                    evaluacion["plan_id"], destinatario["email"], asunto, cuerpo
                )
                estado, detalle = emails.enviar(
                    destinatario["email"], asunto, cuerpo, evaluacion["plan_id"]
                )
                db.marcar_notificacion(nid, estado, detalle)
                resultado["destinos"] += 1
                if estado == "error":
                    hubo_error = True
            if hubo_error:
                # Libera la clave: la próxima revisión (cada 6 h) volverá a intentarlo.
                liberar_reserva()
                resultado["errores"] += 1
            else:
                resultado["alertas"] += 1
        except Exception:
            liberar_reserva()
            resultado["errores"] += 1
            traceback.print_exc()
    return resultado


def bucle_verificacion(stop_event, intervalo=INTERVALO_VERIFICACION):
    """Verifica al iniciar y luego cada seis horas hasta que se detenga el servidor."""
    while not stop_event.is_set():
        try:
            verificar_alertas()
        except Exception:
            traceback.print_exc()
        if stop_event.wait(intervalo):
            break


def iniciar_verificador():
    stop_event = threading.Event()
    hilo = threading.Thread(
        target=bucle_verificacion, args=(stop_event,), name="alertas-evaluaciones", daemon=True
    )
    hilo.start()
    return stop_event, hilo
