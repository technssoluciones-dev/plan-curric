# CONTRATOS — PlanCurric (trabajo en paralelo, 4 cuentas)

Este archivo es el único canal de coordinación entre cuentas. Va en `docs/CONTRATOS.md`.
Regla: si necesitas algo de otra cuenta, o cambias algo que otra usa, **escríbelo aquí** (sección "Pedidos / cambios") y haz push a `main` solo de este archivo.

## 1. Propietarios de archivos (nadie toca archivos ajenos)

| Cuenta | Rama | Archivos propios |
|---|---|---|
| **A – Núcleo/API** | `feat/nucleo-api` | `app/server.py` (solo el hook de rutas), `app/db.py` (todas las migraciones nuevas), `app/rutas_api.py`, `app/api_tokens.py`, `scripts/test_api.py` |
| **B – Importación + plantillas** | `feat/importacion-plantillas` | `app/importador_zip.py`, `app/rutas_importacion.py`, `app/rutas_plantillas.py`, `scripts/test_importacion.py`, `scripts/test_plantillas.py` |
| **C – Frontend** | `feat/frontend` | `web/*` salvo los archivos de D (se crean archivos nuevos: `dashboard.js`, `importacion.js`, `plantillas.js`, `tokens.js`; en `app.js` solo cambios mínimos de enganche, y solo C toca `app.js`, `index.html` y `style.css`) |
| **D – Dashboard/PDF/SSE/docs** | `feat/dashboard-pdf-sse` | `app/estadisticas.py`, `app/reporte_pdf.py`, `app/eventos.py`, `app/rutas_dashboard.py`, `web/notif.js` (notificaciones en vivo, cliente), `web/selector_plantillas.js` (selector para insertar plantillas al observar), `scripts/test_dashboard.py`, `scripts/test_pdf.py`, `README.md`, `iniciar.bat` |

Archivos existentes que **nadie** modifica salvo A (y solo lo indicado): `app/server.py`, `app/db.py`.
`parser_docx.py`, `analyzer.py`, `emails.py`, etc.: se **usan**, no se modifican. Si hace falta un cambio, pedirlo abajo.

## 2. Hook de rutas (lo implementa A primero, ~1 hora; B, C y D mientras tanto trabajan en su lógica pura)

Cada módulo `app/rutas_*.py` expone dos diccionarios. La clave es el **primer segmento después de `/api/`**.

```python
# app/rutas_ejemplo.py
def _handler_get(h, usuario, partes, query):
    # h = instancia del handler (usa h._json(status, obj), h._error(status, msg), h._leer_cuerpo())
    # usuario = dict del usuario autenticado (ya validado), partes = path.split("/"), query = parse_qs
    return h._json(200, {...})

GET  = {"dashboard": _handler_get}
POST = {}
```

En `server.py`, A agrega, justo después de validar la sesión en `do_GET` y `do_POST`, un bucle que busca `partes[1]` en `GET`/`POST` de los módulos `rutas_api`, `rutas_importacion`, `rutas_plantillas`, `rutas_dashboard` y delega. Importación con `try/except ImportError` para que un módulo ausente no rompa el servidor.

Excepción: `/api/v1/*` usa token de API (ver 3.A) en vez de sesión; A lo resuelve antes de exigir sesión.

Roles existentes: `utp` y profesor (`rol != "utp"`). Un profesor solo ve lo suyo (`usuario_id`).

## 3. Contratos por cuenta

### 3.A Núcleo/API (A)
Migraciones (en `db.py`, con `CREATE TABLE IF NOT EXISTS`, mismo estilo que las existentes):
```sql
CREATE TABLE IF NOT EXISTS plantillas_observacion (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  usuario_id INTEGER NOT NULL,          -- autor (UTP)
  titulo TEXT NOT NULL,
  texto TEXT NOT NULL,
  categoria TEXT DEFAULT '',            -- p.ej. 'objetivos', 'evaluacion', 'formato'
  creado TEXT NOT NULL                  -- ISO
);
CREATE TABLE IF NOT EXISTS api_tokens (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,      -- sha256 del token; el token en claro se muestra una sola vez
  usuario_id INTEGER NOT NULL,
  activo INTEGER NOT NULL DEFAULT 1,
  creado TEXT NOT NULL,
  ultimo_uso TEXT
);
```
Funciones en `db.py` que B y A usan: `listar_plantillas()`, `crear_plantilla(usuario_id, titulo, texto, categoria)`, `actualizar_plantilla(id, **campos)`, `eliminar_plantilla(id)`, `crear_token(nombre, usuario_id)`, `usuario_de_token(token)`, `listar_tokens()`, `revocar_token(id)`.

Endpoints (UTP):
- `GET  /api/tokens` → `{"tokens":[{"id","nombre","activo","creado","ultimo_uso"}]}`
- `POST /api/tokens` body `{"nombre"}` → `{"id","token":"<solo esta vez>"}`
- `POST /api/tokens/<id>/revocar` → `{"ok":true}`

API de integración (autenticación: `Authorization: Bearer <token_api>`, solo lectura, rol UTP):
- `GET /api/v1/planificaciones?estado=&asignatura=&curso=` → `{"planificaciones":[...]}` (misma forma que `/api/planificaciones`)
- `GET /api/v1/planificaciones/<id>` → `{"planificacion":{...},"revisiones":[...]}`
- `GET /api/v1/usuarios` → `{"usuarios":[...sin password...]}`

### 3.B Importación masiva + plantillas (B)
Importación (UTP):
- `POST /api/importacion/zip` cuerpo = bytes del ZIP, header `X-Filename: lote.zip`; opcional `?docente_id=` (si no, intenta asignar por nombre/correo; si no se puede, estado `sin_docente`).
  Respuesta: `{"total":N,"importadas":[{"archivo","plan_id","puntaje"}],"duplicadas":[{"archivo"}],"errores":[{"archivo","motivo"}]}`
  Reglas: solo `.docx`/`.pdf`; ignorar carpetas ocultas y `__MACOSX`; anti zip-bomb (máx. 200 archivos, 100 MB descomprimido, sin rutas con `..`); duplicados por huella usando `db.huella_ya_importada`; guardar con `db.guardar_planificacion_importada`; analizar con `analyzer` igual que el flujo normal.
Plantillas (UTP escribe, todos leen):
- `GET /api/plantillas-observacion?categoria=` → `{"plantillas":[{"id","titulo","texto","categoria","creado"}]}`
- `POST /api/plantillas-observacion` body `{"titulo","texto","categoria"}` → `{"id"}` (UTP)
- `POST /api/plantillas-observacion/<id>/editar` body `{...campos}` → `{"ok":true}` (UTP)
- `POST /api/plantillas-observacion/<id>/eliminar` → `{"ok":true}` (UTP)
Semilla: B incluye ~10 plantillas iniciales razonables, cargadas solo si la tabla está vacía.

### 3.C Frontend (C)
(Reparto: D entrega `web/notif.js` y `web/selector_plantillas.js` como scripts autónomos que exponen `window.PlanCurricNotif.iniciar()` y `window.PlanCurricPlantillas.abrirSelector(textarea)`. C los incluye en `index.html` y los llama desde `app.js`.)
Consume los contratos de A, B y D. Mientras no estén listos, usar un `web/mock_api.js` activable con `?mock=1`. Entrega:
- Vista **Dashboard** (UTP) con gráficos en SVG/canvas sin librerías, usando `GET /api/dashboard`.
- Botón **Descargar reporte PDF** en el detalle de cada planificación (`/api/reportes/plan/<id>.pdf`).
- Pantalla **Importar lote (ZIP)** con barra de progreso y tabla de resultados.
- **Plantillas de observación**: pantalla de administración (UTP). El selector para insertar texto lo entrega D (ver arriba); C solo lo engancha.
- **Notificaciones en vivo**: las entrega D (`web/notif.js`); C solo las engancha en la campana.
- **Tokens de API** (UTP): crear, ver una vez, revocar.

### 3.D Dashboard, PDF, SSE y docs (D)
- `GET /api/dashboard` (UTP) →
```json
{
  "por_estado": {"enviada":0,"observada":0,"aprobada":0,"en_ejecucion":0,"cerrada":0},
  "por_asignatura": [{"asignatura":"","total":0,"puntaje_promedio":0.0,"avance_promedio":0.0}],
  "por_docente": [{"docente":"","total":0,"observadas":0,"avance_promedio":0.0}],
  "puntaje_promedio_global": 0.0,
  "serie_mensual": [{"mes":"2026-11","enviadas":0,"aprobadas":0}]
}
```
  Profesor: misma forma, solo con sus datos.
- `GET /api/reportes/plan/<id>.pdf` → `application/pdf` con resumen, 10 criterios con puntaje, observaciones, historial. Dueño del plan o UTP. Librería: `reportlab` como dependencia **opcional**; si no está instalada, responder HTML imprimible con `Content-Type: text/html` (`/api/reportes/plan/<id>.html`). Documentarlo en README.
- `GET /api/eventos` → SSE (`text/event-stream`); eventos `{"tipo":"plan_enviada|plan_observada|plan_aprobada|notificacion","plan_id":N,"mensaje":"..."}`. Cada usuario recibe solo los suyos (UTP, todos). `eventos.publicar(tipo, plan_id, mensaje, usuario_ids=None)` es la función que A llamará desde `server.py` en los cambios de estado (A la integra cuando D la publique; hasta entonces es no-op).
  Verificar que el servidor usa `ThreadingHTTPServer`; si no, pedirle a A que lo cambie.
- `web/notif.js`: `EventSource('/api/eventos')`, contador en la campana y fallback a polling cada 30 s. `web/selector_plantillas.js`: modal para elegir una plantilla (`GET /api/plantillas-observacion`) e insertarla en un textarea.
- README actualizado (nuevas funciones, endpoints, tokens) y marcar roadmap.

## 4. Flujo de trabajo

1. Cada cuenta: `git checkout -b <su rama>`; commits pequeños; push frecuente.
2. Antes de empezar cada bloque: `git fetch origin && git rebase origin/main`.
3. PR a `main` solo cuando sus pruebas (`scripts/test_*.py`) pasan. Las pruebas existentes (`test_flujo.py`, `test_parser.py`, etc.) deben seguir pasando.
4. Orden de merge: A → B → D → C. Quien hace merge es el dueño del repo.
5. Estilo: Python 3.10+, solo biblioteca estándar (salvo `reportlab` opcional), JS vanilla sin build, textos de UI en español.

## 4b. Protocolo de relevo (una cuenta se puede quedar sin tokens en cualquier momento)

Solo **una cuenta activa por rol** a la vez. Cada rol tiene un archivo de estado: `docs/estado-A.md`, `docs/estado-B.md`, `docs/estado-C.md`, `docs/estado-D.md` (el dueño del rol lo edita en su rama; si el relevo es urgente, push solo de ese archivo a la rama del rol).

Formato obligatorio del archivo de estado:
```
# Estado rol X
Última actualización: <fecha hora> por cuenta <n>
## Checklist (pasos numerados; el mismo orden que en el prompt)
- [x] 1. ...
- [ ] 2. ... (en curso: qué falta exactamente)
## Decisiones tomadas
- ...
## Siguiente paso concreto
- ...
## Cómo probar lo hecho
- comando(s)
```
Reglas para **toda** cuenta:
1. **Commit + push después de cada paso numerado** (aunque sea parcial, con mensaje `WIP paso N: ...` si no está completo). Nada de trabajo largo sin subir.
2. Actualiza el archivo de estado **antes** de empezar un paso y **después** de terminarlo. Si crees que te quedan pocos tokens, actualiza el estado primero y haz push.
3. **Cuenta de relevo:** empieza por `git fetch`, checkout de la rama del rol, lee `docs/CONTRATOS.md` y `docs/estado-<rol>.md`, ejecuta las pruebas existentes de su rol y continúa desde "Siguiente paso concreto". No rehagas lo ya marcado `[x]` salvo que las pruebas fallen.
4. Los pasos deben caber en una sesión corta: si un paso parece grande, divídelo en sub-pasos (`2a`, `2b`) en el archivo de estado antes de empezarlo.

## 5. Cronograma

- **Día 1 mañana:** A: migraciones + hook de rutas + tokens (PR corto, merge rápido). B, C, D: lógica pura, mocks y tests.
- **Día 1 tarde – Día 2:** funcionalidades en paralelo.
- **Día 3:** integración (C conecta con APIs reales), prueba de flujo completo con planificaciones reales, correcciones, README.

## 6. Pedidos / cambios entre cuentas

(Formato: `[fecha] DE → PARA: pedido. Estado: pendiente/hecho`)
