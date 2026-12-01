# PlanCurric — Sistema de Planificaciones para UTP

Sistema web completo para que el equipo técnico pedagógico (UTP) reciba, analice, apruebe y haga seguimiento de las planificaciones de unidad que envían los profesores en formato **Word (.docx)** o **PDF**, usando el formato oficial **"Planificación por unidad"**.

---

## 🎯 Flujo principal (como en el video, adaptado al colegio real)

1. **Profesor** envía su planificación (Word/PDF) por email a la casilla UTP o la sube directo al sistema
2. **Sistema** la parsea automáticamente (extrae OA, ruta de aprendizaje, habilidades, indicadores, evaluaciones, etc.)
3. **Motor de análisis** evalúa 10 criterios del formato oficial → puntaje 0–100 + recomendación (aprobar / ajustes / retroalimentación)
4. **UTP** revisa en el panel, ve el análisis detallado y decide: **Aprobar** u **Observar** (con mensaje)
5. **Correo automático** al profesor con la decisión y retroalimentación (análisis incluido si es observación)
6. **Profesor** reenvía versión corregida si fue observada → vuelta al paso 2
7. **Aprobada** → profesor registra **avance clase a clase** (checkboxes en la ruta)
8. **UTP** ve avance en tiempo real y cierra la unidad al finalizar

---

## 📦 Qué incluye el proyecto

```
plan-curric/
├── app/
│   ├── server.py          # Servidor HTTP (stdlib, sin deps externas) + API REST
│   ├── db.py              # SQLite: usuarios, planificaciones, versiones, notificaciones
│   ├── parser_docx.py     # Parser del formato oficial .docx (y best-effort PDF)
│   ├── analyzer.py        # Motor de análisis automático (10 criterios + sugerencias IA)
│   └── emails.py          # SMTP (envío) + IMAP (importar de casilla UTP)
├── web/
│   ├── index.html         # SPA completa (login, panel, tablas, detalle, modales)
│   ├── style.css          # UI responsive, modo claro, badges, tablas, barras
│   └── app.js             # Lógica frontend: navegación, formularios, modales, toast
├── data/                  # Se crea al arrancar: plancurric.db, archivos/, outbox/
├── config.json            # Config SMTP/IMAP, colegio, plantillas de correo
├── iniciar.bat            # Lanza el servidor (Windows)
└── scripts/
    ├── test_parser.py     # Prueba parser con doc real
    └── test_flujo.py      # Prueba integral API (login → subir → UTP → avance)
```

---

## 🚀 Inicio rápido (Windows)

1. **Requisitos**: Python 3.10+ (el proyecto usa el Python embebido de DSH en `C:\Users\Hans\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`)
2. Doble clic en **`iniciar.bat`**  
   → Abre `http://localhost:8765`
3. **Credenciales iniciales**:
   - UTP: usuario `utp` / clave `utp2026`
   - Profesor demo: `profesor` / `profe2026`
   > ⚠️ **Cámbialas en "Profesores" al entrar**

---

## ⚙️ Configuración (desde la UI → ⚙️ Configuración)

| Sección | Qué configurar |
|---------|----------------|
| **Correo saliente (SMTP)** | Servidor, puerto, usuario, clave, remitente, STARTTLS. Sin esto, los correos se guardan en `data/outbox/*.eml` |
| **Casilla de entrada (IMAP)** | Servidor, puerto, usuario, clave, carpeta (INBOX). Para importar planificaciones que llegan por email |
| **Colegio y plantillas** | Nombre, asuntos de aprobación/observación, firma, puerto del sistema |

> **Importación por email**: Los profesores envían su planificación a la casilla IMAP configurada. El botón **📥 Revisar casilla UTP** (en "Correos") baja los adjuntos `.docx/.pdf`, los asocia al profesor por **email registrado** y dispara el análisis + notificación automática.

---

## 🗂️ Estructura de la base de datos (SQLite)

- `usuarios` — nombre, email, rol (utp/profesor), asignaturas, password hash (PBKDF2), activo
- `sesiones` — token HttpOnly, expiración 14 días
- `planificaciones` — todos los campos parseados + estado, puntaje, análisis JSON, avance, versión
- `versiones_plan` — historial: creada, editada, nueva_version, analisis, observada, aprobada, ejecucion, cerrada
- `notificaciones` — log de correos: destino, asunto, cuerpo, estado (enviada/outbox/error)

---

## 🔐 Roles y permisos

| Acción | UTP | Profesor (dueño) |
|--------|-----|------------------|
| Ver todas las planificaciones | ✅ | ❌ (solo las suyas) |
| Subir/importar planificación | ✅ | ✅ (la suya) |
| Reenviar versión corregida | ✅ | ✅ (si estado = observada) |
| Editar campos (corregir parseo) | ✅ | ❌ |
| Reanalizar | ✅ | ❌ |
| **Decidir: Aprobar / Observar** | ✅ | ❌ |
| Cerrar unidad | ✅ | ❌ |
| Registrar avance (checkboxes) | ✅ | ✅ (si aprobada/en_ejecucion) |
| Gestionar usuarios | ✅ | ❌ |
| Configurar SMTP/IMAP | ✅ | ❌ |
| Ver log de correos | ✅ | ❌ |

---

## 📐 Análisis automático (10 criterios, 100 pts)

| Criterio | Pts | Qué verifica |
|----------|-----|--------------|
| Identificación | 15 | Asignatura, curso, docente, unidad |
| Período y carga | 10 | Fechas válidas, clases/semana 1–8 |
| OA basales | 10 | Al menos 1 OA declarado |
| OAT | 5 | OAT registrados |
| Ruta de aprendizaje | 20 | Clases con OA + objetivo, cobertura ≥60% |
| Habilidades e indicadores | 15 | ≥70% clases con ambos |
| Adecuaciones (DUA) | 5 | Presentes donde corresponda |
| Evaluaciones | 15 | Instrumento, procedimiento, OA evaluados, hay formativa |
| Estrategias y materiales | 5 | ≥2 estrategias + materiales |
| Coherencia OA ruta vs basales | 5 | OA de ruta ⊆ OA basales |

**Recomendación final**:
- ≥85 y sin críticos → **Aprobar**
- 55–84 o con alertas → **Ajustes menores**
- <55 o con críticos → **Solicitar retroalimentación**

**Sugerencias IA extra** (informativas): OA declarados sin usar, habilidades/indicadores idénticos en todas las clases, falta evaluación formativa.

> **La decisión final SIEMPRE la toma UTP**. El análisis es una recomendación fundamentada.

---

## 📧 Correos automáticos

| Evento | Destino | Contenido |
|--------|---------|-----------|
| Nueva planificación recibida | UTP | Resumen + puntaje + recomendación |
| Nueva versión (profesor reenvía) | UTP | Alerta de versión nueva |
| **Aprobada** | Profesor | "aprobada" + mensaje UTP opcional |
| **Observada** | Profesor | Mensaje claro por sección del documento (sin puntajes) |
| Confirmación recepción (importación email) | Profesor | "Recibimos tu planificación" (sin puntaje) |

### Mensaje al docente: tres modos

En el modal **Enviar retroalimentación**, la jefatura UTP revisa el correo antes de enviarlo y elige:

1. **Combinar mi mensaje con las sugerencias del sistema** (por defecto): su texto personal primero y luego los ajustes concretos detectados.
2. **Enviar solo mi mensaje**: únicamente lo que escribió la jefatura.
3. **Enviar solo el mensaje del sistema**: el texto generado automáticamente.

El mensaje del sistema se organiza por **secciones del documento** ("Período y cantidad de clases", "Evaluaciones", "Habilidades e indicadores por clase"…), separa lo necesario para aprobar de lo opcional y **no muestra puntajes ni criterios internos**. El puntaje queda solo en el panel de UTP.

Sin SMTP configurado → `.eml` en `data/outbox/` (abrir con Outlook/Thunderbird para ver).

### Evitar que los correos caigan en spam

El código ya envía `Date`, `Message-ID`, `MIME-Version`, `Content-Language`, versión texto + HTML y un nombre visible coherente. Pero la entregabilidad depende sobre todo del **dominio remitente**:

1. **Usuario y Remitente deben ser la misma casilla** (mismo dominio). Si no coinciden, los filtros lo marcan como suplantación.
2. El dominio debe publicar **SPF, DKIM y DMARC**. En Google Workspace: SPF `v=spf1 include:_spf.google.com ~all`, DKIM activado en el panel de administración y DMARC `v=DMARC1; p=none; rua=mailto:...` para empezar.
3. **Evita cuentas Gmail/Outlook personales** para correos institucionales. Usa una casilla `@colegio.cl` o una API con dominio verificado (Brevo/Resend, ya soportadas).
4. Configura `utp_nombre` con el **nombre real** de la persona, no con un cargo genérico.
5. Si un correo ya cayó en spam, pide al destinatario marcarlo como “No es spam” una vez; eso mejora la reputación de la cuenta.

---

## 🧪 Pruebas

```bash
# Parser con el doc real
python scripts/test_parser.py

# Flujo completo API (requiere servidor corriendo)
python scripts/test_flujo.py

# Mensaje al docente (sin puntajes ni jerga) y modos de envío
python -m unittest scripts.test_mensaje_docente
python -m unittest scripts.test_config_email
python -m unittest scripts.test_email_entrega

# Recuperar planes desde data/archivos si la base quedó vacía
python scripts/recuperar_planes.py            # simulación
python scripts/recuperar_planes.py --aplicar  # crea los planes
```

---

## 📝 Formato de planificación soportado

El parser entiende el **formato oficial "Planificación por unidad"** (tabla Word con celdas combinadas):

- **Identificación**: Asignatura y Curso, Docente, Nombre de Unidad, Fechas, Cantidad de clases
- **Detalle curricular**: Objetivos basales (solo números OA), OAT
- **Ruta de aprendizaje**: 1 fila por clase → Eje-OA, Objetivo/meta, Adecuación, Habilidades, Indicadores, Rango páginas
- **Estrategias didácticas**: Checklist (interdisciplinario, colaborativo, individual, investigación, exposiciones, celulares, debate, informes, escritura creativa, aula invertida, grupos/roles, práctico, entorno, presentaciones, intereses)
- **Materiales/Espacios**: Texto libre
- **Evaluación**: Tipo, OA evaluados, Instrumento, Procedimiento

> **PDF**: extracción best-effort de texto + regex para precargar campos (el usuario completa/edita en la UI).

---

## 🛠️ Detalles técnicos

- **Backend**: Python 3.12, solo stdlib (`http.server`, `sqlite3`, `email`, `imaplib`, `smtplib`, `json`, `docx` via `python-docx` embebido)
- **Frontend**: Vanilla JS (ES6), CSS Grid/Flexbox, sin build, sin dependencias
- **Seguridad**: Passwords PBKDF2-SHA256 (200k iter), tokens HttpOnly SameSite=Lax, roles en servidor, validación de ownership
- **Concurrencia**: `ThreadingHTTPServer` + `sqlite3` con `check_same_thread=False` + lock global
- **Archivos**: Guardados en `data/archivos/YYYYMMDD-HHMMSS_nombre.docx`

---

## 📋 Roadmap / Ideas futuras

- [ ] Exportar reporte PDF de análisis para archivo físico
- [ ] Dashboard con gráficos de avance por asignatura/docente
- [ ] Importación masiva (zip de planificaciones)
- [ ] Notificaciones en tiempo real (WebSocket / Server-Sent Events)
- [ ] Plantillas de observación frecuentes (snippets UTP)
- [ ] API para integración con SIGE / plataforma del colegio

---

## 📄 Licencia

Uso interno educativo. Adaptado al formato oficial de planificación de unidad del colegio.

---

**Desarrollado con ❤️ para el equipo UTP** — *PlanCurric v1.0*