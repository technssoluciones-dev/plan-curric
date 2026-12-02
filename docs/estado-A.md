# Estado rol A
Última actualización: 2026-12-02 por cuenta A

## Checklist
- [x] 1. db.py: tablas `plantillas_observacion` y `api_tokens` + funciones del contrato 3.A
- [x] 2. server.py: hook de rutas (módulos rutas_api, rutas_importacion, rutas_plantillas, rutas_dashboard con try/except ImportError); `/api/v1` resuelto con token antes de exigir sesión
- [ ] 3. api_tokens.py y rutas_api.py (/api/tokens y /api/v1/*)
- [ ] 4. Llamar `eventos.publicar` desde server.py (esperando a D)
- [ ] 5. scripts/test_api.py
- [ ] 6. Revisión de seguridad

## Decisiones tomadas
- `ThreadingHTTPServer` ya estaba en uso; no se cambió.
- No se crearon módulos vacíos de B y D (`rutas_importacion`, `rutas_plantillas`, `rutas_dashboard`): el hook los ignora si no existen y crearlos aquí causaría conflictos de merge con sus ramas.
- El hook se ejecuta justo después de validar la sesión y antes de las rutas internas; una clave registrada por un módulo tiene prioridad sobre las rutas de server.py. Si dos módulos registran la misma clave, gana el primero de la lista (rutas_api, rutas_importacion, rutas_plantillas, rutas_dashboard) y se avisa por consola.
- `/api/v1/*` autentica SOLO con `Authorization: Bearer <token_api>` (no cookie de sesión); POST a `/api/v1` responde 405.
- `db.crear_token(nombre, usuario_id)` devuelve `{"id", "token"}`; `db.usuario_de_token(token)` devuelve el usuario sin `password_hash`/`password_salt` y actualiza `ultimo_uso`.
- `db.listar_planificaciones` acepta ahora `curso=` (filtro LIKE, igual que asignatura).

## Siguiente paso concreto
- Paso 3: crear `app/api_tokens.py` y completar `app/rutas_api.py`.

## Cómo probar lo hecho
- `python scripts/test_api.py`
