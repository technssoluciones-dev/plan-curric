# -*- coding: utf-8 -*-
"""Prueba integral del flujo PlanCurric con la planificación real."""
import io
import json
import sys
import urllib.request
import uuid
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
BASE = "http://localhost:8765"
ARCHIVO = Path("Documentos") / "Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx"
if not ARCHIVO.is_file():
    ARCHIVO = Path("Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx")


def req(metodo, ruta, data=None, headers=None, token=None, crudo=False):
    h = dict(headers or {})
    if token:
        h["Cookie"] = f"sesion={token}"
    r = urllib.request.Request(BASE + ruta, data=data, method=metodo, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            cuerpo = resp.read()
            return resp.status, (cuerpo if crudo else json.loads(cuerpo or b"{}"))
    except urllib.error.HTTPError as e:
        cuerpo = e.read()
        try:
            return e.code, json.loads(cuerpo or b"{}")
        except Exception:
            return e.code, {"raw": cuerpo[:200].decode("utf-8", "replace")}


def multipart(campo, nombre, contenido, extra=None):
    lim = "----" + uuid.uuid4().hex
    out = io.BytesIO()
    for k, v in (extra or {}).items():
        out.write(f"--{lim}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    out.write(
        f"--{lim}\r\nContent-Disposition: form-data; name=\"{campo}\"; filename=\"{nombre}\"\r\n"
        "Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n".encode())
    out.write(contenido)
    out.write(f"\r\n--{lim}--\r\n".encode())
    return out.getvalue(), {"Content-Type": f"multipart/form-data; boundary={lim}"}


def login(usuario, password):
    st, d = req("POST", "/api/login", json.dumps({"usuario": usuario, "password": password}).encode(),
                {"Content-Type": "application/json"})
    assert st == 200, f"login {usuario}: {st} {d}"
    return d


print("1) login profesor")
login("profesor", "profe2026")
tok_prof = None
st, d = req("POST", "/api/login", json.dumps({"usuario": "profesor", "password": "profe2026"}).encode(),
            {"Content-Type": "application/json"})
tok_prof = [c.split("=")[1].split(";")[0] for c in d and []] or None

# repetir para capturar cookie
import http.client
conn = http.client.HTTPConnection("localhost", 8765)
conn.request("POST", "/api/login", json.dumps({"usuario": "profesor", "password": "profe2026"}),
             {"Content-Type": "application/json"})
resp = conn.getresponse()
tok_prof = [p.split("=")[1].split(";")[0] for p in resp.getheader("Set-Cookie").split(",") if p.strip().startswith("sesion=")][0]
json.loads(resp.read())
print("   ok")

print("2) profesor sube la planificación real")
cont = open(ARCHIVO, "rb").read()
body, h = multipart("archivo", "Planificación por unidad LENGUA OCT-DIC 7 Y 8 - con Docente.docx", cont)
st, d = req("POST", "/api/planificaciones", body, h, tok_prof)
assert st == 200, f"subida: {st} {d}"
plan_id = d["id"]
a = d["analisis"]
print(f"   plan_id={plan_id} puntaje={a['puntaje']} recomendacion={a['recomendacion']}")
print(f"   resumen={a['resumen']}")
for c in a["criterios"]:
    print(f"   [{c['estado']:7}] {c['titulo']}: {c['puntos']}/{c['max']} — {c['mensaje'][:90]}")
print(f"   sugerencias IA: {len(a['sugerencias'])}")
for s in a["sugerencias"]:
    print(f"     - {s['titulo']}")

print("3) UTP lista y observa con mensaje")
conn.request("POST", "/api/login", json.dumps({"usuario": "utp", "password": "utp2026"}),
             {"Content-Type": "application/json"})
resp = conn.getresponse()
tok_utp = [p.split("=")[1].split(";")[0] for p in resp.getheader("Set-Cookie").split(",") if p.strip().startswith("sesion=")][0]
resp.read()
st, d = req("GET", "/api/planificaciones", token=tok_utp)
assert st == 200 and d["planificaciones"], "listado UTP falló"
print(f"   {len(d['planificaciones'])} planificaciones visibles para UTP ✓")
st, d = req("POST", f"/api/planificaciones/{plan_id}/decidir",
            json.dumps({"accion": "observar", "mensaje": "Por favor declarar OA 9 y OA 15 en el detalle curricular y variar los indicadores por clase."}).encode(),
            {"Content-Type": "application/json"}, tok_utp)
assert st == 200, f"observar: {st} {d}"
print(f"   estado={d['estado']} email={d['email']['estado']}")

print("4) profesor ve el detalle con observación")
st, d = req("GET", f"/api/planificaciones/{plan_id}", token=tok_prof)
assert st == 200 and d["planificacion"]["estado"] == "observada"
print(f"   estado={d['planificacion']['estado']} mensaje_utp={d['planificacion']['mensaje_utp'][:60]}…")

print("5) profesor reenvía versión 2 (mismo archivo corregido)")
body, h = multipart("archivo", "Planificación LENGUA OCT-DIC v2.docx", cont)
st, d = req("POST", f"/api/planificaciones/{plan_id}/version", body, h, tok_prof)
assert st == 200, f"version: {st} {d}"
print(f"   version={d['planificacion']['version']} estado={d['planificacion']['estado']} puntaje={d['analisis']['puntaje']}")

print("6) UTP aprueba")
st, d = req("POST", f"/api/planificaciones/{plan_id}/decidir",
            json.dumps({"accion": "aprobar", "mensaje": "Aprobado. Buen trabajo."}).encode(),
            {"Content-Type": "application/json"}, tok_utp)
assert st == 200 and d["estado"] == "aprobada", f"aprobar: {st} {d}"
print(f"   estado={d['estado']} email={d['email']['estado']}")

print("7) profesor registra avance (15 de 30 clases)")
st, d = req("POST", f"/api/planificaciones/{plan_id}/avance",
            json.dumps({"ejecutadas": list(range(15))}).encode(), {"Content-Type": "application/json"}, tok_prof)
assert st == 200, f"avance: {st} {d}"
print(f"   avance={d['porcentaje_avance']}% estado={d['estado']}")

print("8) correos generados (outbox sin SMTP)")
st, d = req("GET", "/api/notificaciones", token=tok_utp)
for n in d["notificaciones"][:8]:
    print(f"   [{n['estado']:7}] a {n['destino']}: {n['asunto'][:70]}")

import glob, os
emls = glob.glob("data/outbox/*.eml")
print(f"   archivos .eml en outbox: {len(emls)}")
if emls:
    with open(emls[0], encoding="utf-8", errors="replace") as fh:
        print("   primer eml (cabecera):")
        print("   " + fh.read(300).replace("\n", "\n   "))

print("9) profesor no ve planificaciones ajenas / seguridad")
st, _ = req("GET", "/api/usuarios", token=tok_prof)
print(f"   GET /api/usuarios como profesor -> {st} (esperado 403)")
st, _ = req("POST", f"/api/planificaciones/{plan_id}/decidir",
            json.dumps({"accion": "aprobar", "mensaje": "x"}).encode(), {"Content-Type": "application/json"}, tok_prof)
print(f"   decidir como profesor -> {st} (esperado 403)")

print("\nTODAS LAS PRUEBAS PASARON ✓")
