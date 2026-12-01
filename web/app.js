"use strict";
/* PlanCurric — Frontend (vanilla JS) */

let ME = null;
let VISTA = "panel";
let PLAN_ACTUAL = null;
let DETALLE_TAB = "analisis";
const CRONO = { datos: null, alertas: null, mes: "", filtros: { curso: "", asignatura: "", docente: "" }, estado: "proximas" };

/* ---------------------------------------------------------------- utils */
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

function toast(msg, tipo = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast " + tipo;
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.add("hidden"), 4200);
}

async function api(ruta, opciones = {}) {
  const op = { headers: {}, credentials: "same-origin", ...opciones };
  if (op.json !== undefined) {
    op.method = op.method || "POST";
    op.headers["Content-Type"] = "application/json";
    op.body = JSON.stringify(op.json);
    delete op.json;
  }
  const r = await fetch(ruta, op);
  if (r.status === 401 && !ruta.includes("/login")) { mostrarLogin(); throw new Error("Sesión finalizada"); }
  let data = null;
  try { data = await r.json(); } catch { /* vacío */ }
  if (!r.ok) throw new Error((data && data.error) || `Error ${r.status}`);
  return data;
}

function fechaTxt(iso) {
  if (!iso) return "—";
  const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (m) return `${m[3]}-${m[2]}-${m[1]}`;
  return esc(iso);
}
function fechaHora(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return d.toLocaleDateString("es-CL") + " " + d.toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" });
}
const ESTADOS = {
  enviada: ["Enviada", "b-enviada"], en_analisis: ["En análisis", "b-en_analisis"],
  observada: ["Observada", "b-observada"], aprobada: ["Aprobada", "b-aprobada"],
  en_ejecucion: ["En ejecución", "b-en_ejecucion"], cerrada: ["Cerrada", "b-cerrada"],
};
const badgeEstado = (e) => {
  const d = ESTADOS[e] || [e, "b-enviada"];
  return `<span class="badge ${d[1]}">${d[0]}</span>`;
};
const badgeCriterio = (e) => `<span class="badge b-${e}">${{ ok: "OK", alerta: "Alerta", critico: "Crítico", info: "Info" }[e] || e}</span>`;

function modalAbrir(html) {
  $("#modal-contenido").innerHTML = html;
  const titulo = $("#modal-contenido .m-head");
  if (titulo && !titulo.id) titulo.id = "modal-titulo";
  $("#modal").setAttribute("aria-labelledby", titulo ? titulo.id : "modal-titulo");
  $("#modal").showModal();
}
function modalCerrar() { $("#modal").close(); }
$("#modal").addEventListener("close", () => { planPrevioId = null; });

/* ---------------------------------------------------------------- navegación */
function irVista(v) {
  VISTA = v;
  document.querySelectorAll(".vista").forEach((s) => s.classList.add("hidden"));
  $("#vista-" + v).classList.remove("hidden");
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("activo", a.dataset.vista === v));
  ({ panel: renderPanel, planes: renderPlanes, detalle: renderDetalle,
     revision: renderRevision, profesores: renderProfesores, correos: renderCorreos,
     config: renderConfig, cronograma: renderVistaCronograma }[v] || (() => {}))();
}

document.querySelectorAll("#nav a").forEach((a) => a.addEventListener("click", () => irVista(a.dataset.vista)));

function mostrarApp() {
  $("#login-view").classList.add("hidden");
  $("#app-view").classList.remove("hidden");
  $("#side-nombre").textContent = ME.nombre;
  $("#side-rol").textContent = ME.rol === "utp" ? "Equipo UTP" : "Docente";
  document.querySelectorAll("#nav a[data-rol]").forEach((a) => {
    a.classList.toggle("hidden", a.dataset.rol !== ME.rol);
  });
  irVista("panel");
}
function mostrarLogin() {
  $("#app-view").classList.add("hidden");
  $("#login-view").classList.remove("hidden");
}

$("#form-login").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const r = await api("/api/login", { json: { usuario: $("#login-usuario").value, password: $("#login-password").value } });
    const me = await api("/api/me");
    ME = me.usuario;
    mostrarApp();
  } catch (e) {
    const el = $("#login-error");
    el.textContent = e.message;
    el.classList.remove("hidden");
  }
});
$("#btn-logout").addEventListener("click", async () => { await api("/api/logout", { json: {} }); ME = null; mostrarLogin(); });

/* ---------------------------------------------------------------- panel */
async function renderPanel() {
  const d = await api("/api/panel");
  const s = d.stats;
  const esUtp = ME.rol === "utp";
  $("#panel-saludo").textContent = esUtp ? "— centro de planificaciones" : "— mis planificaciones";

  if (esUtp) {
    $("#panel-kpis").innerHTML = `
      ${kpi(s.enviada, "Pendientes de revisión", "kpi-azul", "pendientes")}
      ${kpi(s.observada, "Con observaciones", "kpi-ambar", "observadas")}
      ${kpi(s.aprobada, "Aprobadas", "kpi-verde", "aprobadas")}
      ${kpi(s.en_ejecucion, "En ejecución", "kpi-teal", "ejecucion")}
      ${kpi(s.cerrada, "Cerradas", "kpi-rojo", "cerradas")}
      ${kpi(s.puntaje_promedio ?? "—", "Puntaje análisis prom.", "kpi-azul", "puntaje")}
      ${kpi((s.avance_promedio ?? 0) + "%", "Avance promedio", "kpi-teal", "avance")}`;
  } else {
    $("#panel-kpis").innerHTML = `
      ${kpi(s.mias, "Mis planificaciones", "kpi-azul", "mias")}
      ${kpi(s.observadas, "Requieren ajustes", "kpi-ambar", "observadas")}
      ${kpi(s.aprobadas, "Aprobadas / ejecución", "kpi-verde", "aprobadas")}
      ${kpi((s.avance_promedio ?? 0) + "%", "Mi avance promedio", "kpi-teal", "avance")}`;
  }
  CRONO.alertas = esUtp ? d.alertas : null;
}

/* ---------------------------------------------------------------- cronograma */
async function renderVistaCronograma() {
  $("#cronograma-card").setAttribute("aria-busy", "true");
  $("#crono-contenido").textContent = "Cargando cronograma…";
  try {
    await cargarCronograma();
  } catch (e) {
    $("#crono-contenido").innerHTML = `<p class="crono-vacio">${esc(e.message)}</p>`;
  } finally {
    $("#cronograma-card").setAttribute("aria-busy", "false");
  }
}
const MESES_LARGO = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const DIAS_SEMANA = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];
const EVAL_ESTADOS = {
  realizada: ["Realizada", "b-ok"],
  sin_fecha: ["Sin fecha", "b-cerrada"],
  vencida: ["Vencida", "b-critico"],
  hoy: ["Hoy", "b-observada"],
  proxima: ["Próxima", "b-alerta"],
  programada: ["Programada", "b-info"],
};

function isoPartes(iso) {
  const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m ? { anio: Number(m[1]), mes: Number(m[2]), dia: Number(m[3]) } : null;
}
function isoDePartes(anio, mes, dia) {
  return `${anio}-${String(mes).padStart(2, "0")}-${String(dia).padStart(2, "0")}`;
}
function sumarDiasISO(iso, dias) {
  const p = isoPartes(iso);
  const fecha = new Date(Date.UTC(p.anio, p.mes - 1, p.dia + dias));
  return isoDePartes(fecha.getUTCFullYear(), fecha.getUTCMonth() + 1, fecha.getUTCDate());
}
function cambiarMesISO(iso, delta) {
  const p = isoPartes(iso);
  let mes = p.mes - 1 + delta;
  let anio = p.anio;
  while (mes < 0) { mes += 12; anio -= 1; }
  while (mes > 11) { mes -= 12; anio += 1; }
  return isoDePartes(anio, mes + 1, 1);
}
function mesLargo(iso) {
  const p = isoPartes(iso);
  return `${MESES_LARGO[p.mes - 1]} ${p.anio}`;
}
function fechaLarga(iso) {
  const p = isoPartes(iso);
  return p ? `${p.dia} de ${MESES_LARGO[p.mes - 1]} de ${p.anio}` : "Sin fecha";
}
function badgeEvaluacion(estado, dias) {
  const dato = EVAL_ESTADOS[estado] || EVAL_ESTADOS.programada;
  const detalle = estado === "proxima" && Number.isInteger(dias) ? ` (${dias} d)` : "";
  return `<span class="badge ${dato[1]}">${dato[0]}${detalle}</span>`;
}
function cronoItemsFiltrados() {
  const items = CRONO.datos?.evaluaciones || [];
  return items.filter((item) => Object.entries(CRONO.filtros).every(([campo, valor]) => !valor || item[campo] === valor));
}
function cronoItemsEstado(items, estado) {
  if (estado === "proximas") return items.filter((item) => !item.realizada && item.fecha && item.fecha >= CRONO.datos.hoy);
  if (estado === "vencidas") return items.filter((item) => item.estado === "vencida");
  if (estado === "sin_fecha") return items.filter((item) => item.estado === "sin_fecha");
  if (estado === "realizadas") return items.filter((item) => item.realizada);
  return items;
}
function opcionesCronograma(valores, actual, vacio) {
  return `<option value="">${esc(vacio)}</option>` + valores.map((valor) =>
    `<option value="${esc(valor)}"${valor === actual ? " selected" : ""}>${esc(valor)}</option>`).join("");
}
function renderAvisoAlertas(a) {
  const aviso = $("#crono-aviso");
  if (!aviso) return;
  const errores = a.errores ? ` · ${a.errores} con error` : "";
  aviso.innerHTML = `<b>Revisión automática:</b> ${a.revisadas} evaluaciones revisadas; ${a.alertas} alertas generadas${errores}. UTP recibe avisos 3, 2, 1 y 0 días antes, sin repetir la misma alerta.`;
}
async function cargarCronograma() {
  const datos = await api("/api/cronograma");
  CRONO.datos = datos;
  if (!CRONO.mes) CRONO.mes = datos.hoy.slice(0, 7) + "-01";
  renderCronograma();
}
function datosEvaluacion(item) {
  return `data-plan-id="${item.plan_id ?? ""}" data-calendario-id="${item.calendario_id ?? ""}" data-evaluacion-id="${esc(item.evaluacion_id)}"`;
}
function renderCronograma() {
  const d = CRONO.datos;
  if (!d) return;
  const items = cronoItemsFiltrados();
  const conteos = {
    proximas: cronoItemsEstado(items, "proximas").length,
    vencidas: cronoItemsEstado(items, "vencidas").length,
    sin_fecha: cronoItemsEstado(items, "sin_fecha").length,
    realizadas: cronoItemsEstado(items, "realizadas").length,
    todas: items.length,
  };
  const estados = [
    ["proximas", "Próximas"], ["vencidas", "Vencidas"], ["sin_fecha", "Sin fecha"],
    ["realizadas", "Realizadas"], ["todas", "Todas"],
  ];
  $("#crono-contenido").innerHTML = `
    ${ME.rol === "utp" ? `<div id="crono-aviso" class="crono-aviso" role="status"></div>` : ""}
    <search>
      <form id="crono-filtros" class="crono-filtros" aria-labelledby="crono-titulo">
        <div class="crono-filtro"><label for="crono-curso">Curso</label><select id="crono-curso" name="curso">${opcionesCronograma(d.cursos, CRONO.filtros.curso, "Todos los cursos")}</select></div>
        <div class="crono-filtro"><label for="crono-asignatura">Asignatura</label><select id="crono-asignatura" name="asignatura">${opcionesCronograma(d.asignaturas, CRONO.filtros.asignatura, "Todas las asignaturas")}</select></div>
        <div class="crono-filtro"><label for="crono-docente">Docente</label><select id="crono-docente" name="docente">${opcionesCronograma(d.docentes, CRONO.filtros.docente, "Todos los docentes")}</select></div>
        <div class="crono-filtro-acciones"><button class="btn btn-primary btn-sm" type="submit">Aplicar filtros</button><button class="btn btn-ghost btn-sm" type="button" data-accion="limpiar">Limpiar</button></div>
      </form>
    </search>
    <div class="crono-resumen" aria-label="Resumen de evaluaciones">
      ${estados.map(([clave, texto]) => `<button type="button" class="crono-resumen-btn${CRONO.estado === clave ? " activo" : ""}" data-accion="estado" data-estado="${clave}" aria-pressed="${CRONO.estado === clave}"><b>${conteos[clave]}</b> ${texto}</button>`).join("")}
    </div>
    <div class="crono-cal-head">
      <h4 id="crono-mes-titulo">${esc(mesLargo(CRONO.mes))}</h4>
      <div class="crono-mes-controles">
        <button type="button" class="btn btn-outline btn-sm" data-accion="mes" data-delta="-1" aria-label="Mes anterior">←</button>
        <button type="button" class="btn btn-ghost btn-sm" data-accion="hoy">Hoy</button>
        <button type="button" class="btn btn-outline btn-sm" data-accion="mes" data-delta="1" aria-label="Mes siguiente">→</button>
      </div>
    </div>
    ${renderCalendario(items)}
    <div class="crono-lista-head"><h4>${CRONO.estado === "proximas" ? "Próximas evaluaciones" : "Detalle de evaluaciones"}</h4><span class="muted">${cronoItemsEstado(items, CRONO.estado).length} registro(s)</span></div>
    ${tablaCronograma(cronoItemsEstado(items, CRONO.estado))}`;
  if (CRONO.alertas) renderAvisoAlertas(CRONO.alertas);
}
function renderCalendario(items) {
  const p = isoPartes(CRONO.mes);
  const primero = isoDePartes(p.anio, p.mes, 1);
  const diaSemana = new Date(Date.UTC(p.anio, p.mes - 1, 1)).getUTCDay();
  const desplazamiento = (diaSemana + 6) % 7;
  const inicio = sumarDiasISO(primero, -desplazamiento);
  const porFecha = new Map();
  items.filter((item) => item.fecha && item.fecha.slice(0, 7) === CRONO.mes.slice(0, 7)).forEach((item) => {
    if (!porFecha.has(item.fecha)) porFecha.set(item.fecha, []);
    porFecha.get(item.fecha).push(item);
  });
  const celdas = [];
  for (let i = 0; i < 42; i += 1) {
    const iso = sumarDiasISO(inicio, i);
    const parte = isoPartes(iso);
    const delMes = parte.mes === p.mes;
    const evaluaciones = delMes ? (porFecha.get(iso) || []) : [];
    const clases = ["crono-dia"];
    if (!delMes) clases.push("fuera-mes");
    if (iso === CRONO.datos.hoy) clases.push("es-hoy");
    const chips = evaluaciones.slice(0, 2).map((item) => {
      const prefijo = item.realizada ? "Realizada · " : item.estado === "vencida" ? "! " : item.estado === "hoy" ? "Hoy · " : item.estado === "proxima" ? `${item.dias_restantes} d · ` : "";
      const nombre = `${item.curso || "Sin curso"} · ${item.tipo || item.instrumento || "Evaluación"}`;
      return `<button type="button" class="crono-chip e-${esc(item.estado)}" data-accion="editar" ${datosEvaluacion(item)} aria-label="Editar ${esc(nombre)}, ${fechaLarga(iso)}, ${esc((EVAL_ESTADOS[item.estado] || [])[0] || item.estado)}"><span aria-hidden="true">${prefijo}</span>${esc(nombre)}</button>`;
    }).join("");
    const mas = evaluaciones.length > 2 ? `<button type="button" class="crono-mas" data-accion="dia" data-fecha="${iso}">+${evaluaciones.length - 2} más</button>` : "";
    celdas.push(`<td class="${clases.join(" ")}"><div class="crono-dia-num"><time datetime="${iso}">${parte.dia}</time></div><div class="crono-dia-eventos">${chips}${mas}</div></td>`);
  }
  const filas = [];
  for (let i = 0; i < celdas.length; i += 7) filas.push(`<tr>${celdas.slice(i, i + 7).join("")}</tr>`);
  return `<div class="crono-cal-wrap" tabindex="0" role="region" aria-label="Calendario de ${esc(mesLargo(CRONO.mes))}"><table class="crono-calendario"><caption class="visually-hidden">Evaluaciones de ${esc(mesLargo(CRONO.mes))}</caption><thead><tr>${DIAS_SEMANA.map((dia) => `<th scope="col">${dia}</th>`).join("")}</tr></thead><tbody>${filas.join("")}</tbody></table></div>`;
}
function tablaCronograma(items) {
  if (!items.length) return `<div class="crono-vacio"><b>No hay evaluaciones en esta vista.</b><br>Confirma una fecha, cambia los filtros o selecciona “Todas”.</div>`;
  const filas = items.map((item) => {
    const sugerida = !item.fecha && item.fecha_sugerida ? `<br><span class="crono-sugerencia">Sugerida: ${fechaTxt(item.fecha_sugerida)}</span>` : "";
    const fecha = item.fecha ? `<time datetime="${esc(item.fecha)}">${fechaTxt(item.fecha)}</time>` : "—";
    return `<tr>
      <th scope="row" data-label="Fecha">${fecha}${sugerida}</th>
      <td data-label="Curso">${esc(item.curso || "—")}</td>
      <td data-label="Asignatura">${esc(item.asignatura || "—")}</td>
      <td data-label="Docente">${esc(item.docente || "—")}</td>
      <td data-label="Planificación">${esc(item.planificacion || "—")}</td>
      <td data-label="Evaluación"><b>${esc(item.tipo || "—")}</b><br><span class="muted">${esc(item.instrumento || "—")}</span></td>
      <td data-label="Estado">${badgeEvaluacion(item.estado, item.dias_restantes)}</td>
      <td data-label="Acciones"><div class="crono-acciones"><button type="button" class="btn btn-outline btn-sm" data-accion="editar" ${datosEvaluacion(item)}>Editar</button>${item.plan_id ? `<button type="button" class="btn btn-ghost btn-sm" data-accion="plan" data-plan-id="${item.plan_id}">Ver</button>` : ""}</div></td>
    </tr>`;
  }).join("");
  return `<div class="crono-tabla-wrap" tabindex="0" role="region" aria-label="Control de evaluaciones"><table class="tabla crono-tabla"><caption class="visually-hidden">Control de evaluaciones por curso, asignatura, docente y planificación</caption><thead><tr><th scope="col">Fecha</th><th scope="col">Curso</th><th scope="col">Asignatura</th><th scope="col">Docente</th><th scope="col">Planificación</th><th scope="col">Evaluación</th><th scope="col">Estado</th><th scope="col">Acciones</th></tr></thead><tbody>${filas}</tbody></table></div>`;
}
function abrirDia(fecha) {
  const items = cronoItemsFiltrados().filter((item) => item.fecha === fecha);
  const tarjetas = items.map((item) => `
    <li class="crono-dia-item">
      <div><b>${esc(item.curso || "—")} · ${esc(item.asignatura || "—")}</b><br>${esc(item.tipo || "Evaluación")} — ${esc(item.instrumento || "—")}<br><span class="muted">${esc(item.planificacion || "—")}</span></div>
      <div class="crono-acciones">${badgeEvaluacion(item.estado, item.dias_restantes)}<button type="button" class="btn btn-outline btn-sm" data-accion="editar" ${datosEvaluacion(item)}>Editar</button></div>
    </li>`).join("");
  modalAbrir(`<h2 class="m-head" id="modal-titulo">Evaluaciones del ${esc(fechaLarga(fecha))}</h2><div class="m-body"><ul class="crono-dia-lista">${tarjetas}</ul><div class="m-acciones"><button type="button" class="btn btn-ghost" data-accion="cerrar">Cerrar</button></div></div>`);
}
function editarEvaluacion(planId, evaluacionId, calendarioId = "") {
  let item = (CRONO.datos?.evaluaciones || []).find((ev) =>
    ev.evaluacion_id === evaluacionId &&
    ((calendarioId !== "" && ev.calendario_id === Number(calendarioId)) ||
     (calendarioId === "" && planId !== null && ev.plan_id === Number(planId)))
  );
  if (!item && PLAN_ACTUAL?.id === Number(planId)) {
    const evaluacion = (PLAN_ACTUAL.evaluaciones || []).find((ev) => ev.id === evaluacionId);
    if (evaluacion) item = {
      ...evaluacion, evaluacion_id: evaluacion.id, plan_id: PLAN_ACTUAL.id,
      curso: PLAN_ACTUAL.curso, asignatura: PLAN_ACTUAL.asignatura,
      docente: PLAN_ACTUAL.profesor_sistema || PLAN_ACTUAL.docente_nombre,
      planificacion: PLAN_ACTUAL.nombre_unidad || PLAN_ACTUAL.archivo_nombre,
      estado: evaluacion.realizada ? "realizada" : evaluacion.fecha ? "programada" : "sin_fecha",
      dias_restantes: null,
    };
  }
  if (!item) return toast("La evaluación ya no está disponible", "error");
  const sugerida = item.fecha_sugerida && item.fecha_sugerida !== item.fecha
    ? `<p id="eval-sugerencia" class="crono-sugerencia">Sugerencia detectada en el documento: <b>${fechaTxt(item.fecha_sugerida)}</b>. <button type="button" class="btn btn-ghost btn-sm" id="usar-sugerencia">Usar sugerencia</button></p>` : "";
  modalAbrir(`
    <h2 class="m-head" id="modal-titulo">Programar evaluación</h2>
    <div class="m-body">
      <div class="crono-eval-contexto"><b>${esc(item.curso || "—")} · ${esc(item.asignatura || "—")}</b><br>${esc(item.planificacion || "—")}<br><span class="muted">${esc(item.tipo || "—")} — ${esc(item.instrumento || "—")}</span></div>
      <form id="form-editar-evaluacion" aria-labelledby="modal-titulo">
        <label for="eval-fecha">Fecha de evaluación (opcional)</label>
        <input id="eval-fecha" name="fecha" type="date" value="${esc(item.fecha)}" aria-describedby="eval-ayuda${item.fecha_sugerida ? " eval-sugerencia" : ""}">
        <p id="eval-ayuda" class="muted">${item.origen === "calendario" ? "La fecha viene del calendario mensual. Puedes corregirla o dejarla vacía si aún no está programada." : "La fecha debe confirmarse aquí. Déjala vacía si aún no está programada."}</p>
        ${sugerida}
        <label class="crono-check" for="eval-realizada"><input id="eval-realizada" name="realizada" type="checkbox"${item.realizada ? " checked" : ""}> Evaluación realizada</label>
        <div id="eval-error" class="crono-error hidden" role="alert"></div>
        <div class="m-acciones"><button type="button" class="btn btn-ghost" data-accion="cerrar">Cancelar</button><button type="submit" class="btn btn-primary" id="eval-guardar">Guardar cambios</button></div>
      </form>
    </div>`);
  if ($("#usar-sugerencia")) $("#usar-sugerencia").addEventListener("click", () => { $("#eval-fecha").value = item.fecha_sugerida; });
  $("#form-editar-evaluacion").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const error = $("#eval-error");
    error.classList.add("hidden");
    $("#eval-guardar").disabled = true;
    try {
      const ruta = item.origen === "calendario"
        ? `/api/calendarios/${item.calendario_id}/evaluacion`
        : `/api/planificaciones/${item.plan_id}/evaluacion`;
      const r = await api(ruta, { json: {
        evaluacion_id: item.evaluacion_id,
        fecha: $("#eval-fecha").value,
        realizada: $("#eval-realizada").checked,
      } });
      if (item.origen !== "calendario") PLAN_ACTUAL = r.planificacion;
      modalCerrar();
      toast("Evaluación actualizada", "ok");
      await cargarCronograma();
      if (VISTA === "detalle") await renderDetalle();
    } catch (e) {
      error.textContent = e.message;
      error.classList.remove("hidden");
      $("#eval-guardar").disabled = false;
    }
  });
}
function editarDesdeBoton(boton) {
  editarEvaluacion(boton.dataset.planId || null, boton.dataset.evaluacionId, boton.dataset.calendarioId || "");
}
function modalSubirCalendario() {
  const esUtp = ME.rol === "utp";
  const selector = esUtp ? `
    <label for="up-docente">Docente (obligatorio)</label>
    <select id="up-docente" name="docente_id" required aria-describedby="cal-ayuda"${esUtp ? " autofocus" : ""}>
      <option value="">Selecciona un docente</option>
    </select>` : "";
  modalAbrir(`
    <h2 class="m-head" id="modal-titulo">Subir calendario mensual de evaluaciones</h2>
    <div class="m-body">
      <p id="cal-ayuda" class="muted">Sube el calendario Word (.docx) con el mes, curso y días del mes. PlanCurric detectará las asignaturas y descripciones. Si vuelves a subir el mismo mes y curso del docente, actualizará ese calendario sin duplicarlo.</p>
      <form id="form-subir-calendario" action="/api/calendarios" method="POST" aria-labelledby="modal-titulo">
        ${selector}
        <label for="cal-archivo">Calendario mensual (.docx)</label>
        <input id="cal-archivo" name="archivo" type="file" accept=".docx" required aria-describedby="cal-ayuda"${esUtp ? "" : " autofocus"}>
        <div id="cal-error" class="crono-error hidden" role="alert"></div>
        <div class="m-acciones">
          <button type="button" class="btn btn-ghost" data-accion="cerrar">Cancelar</button>
          <button type="submit" class="btn btn-primary" id="cal-enviar">Importar evaluaciones</button>
        </div>
      </form>
    </div>`);
  if (esUtp) {
    api("/api/usuarios").then((d) => {
      const sel = $("#up-docente");
      if (!sel) return;
      d.usuarios.filter((u) => u.rol === "profesor" && u.activo).forEach((u) => {
        sel.insertAdjacentHTML("beforeend", `<option value="${u.id}">${esc(u.nombre)} (${esc(u.email)})</option>`);
      });
    }).catch((e) => {
      const error = $("#cal-error");
      if (!error) return;
      error.textContent = `No se pudieron cargar los docentes: ${e.message}`;
      error.classList.remove("hidden");
    });
  }
  $("#form-subir-calendario").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const error = $("#cal-error");
    error.textContent = "";
    error.classList.add("hidden");
    const fd = new FormData();
    const archivo = $("#cal-archivo").files[0];
    fd.append("archivo", archivo, archivo.name);
    if (esUtp) fd.append("docente_id", $("#up-docente").value);
    $("#cal-enviar").disabled = true;
    try {
      const r = await api("/api/calendarios", { method: "POST", body: fd });
      CRONO.mes = `${r.calendario.mes}-01`;
      CRONO.filtros = { curso: "", asignatura: "", docente: "" };
      CRONO.estado = "todas";
      await cargarCronograma();
      const avisos = (r.advertencias || []).length
        ? `<ul class="cal-resultado-avisos">${r.advertencias.map((aviso) => `<li>${esc(aviso)}</li>`).join("")}</ul>` : "";
      modalAbrir(`
        <h2 class="m-head" id="modal-titulo">Calendario ${r.actualizada ? "actualizado" : "importado"}</h2>
        <div class="m-body">
          <p role="status"><b>${esc(mesLargo(CRONO.mes))} · ${esc(r.calendario.curso)}</b><br>${r.calendario.evaluaciones.length} evaluaciones disponibles en el cronograma.</p>
          ${avisos}
          <div class="m-acciones"><button type="button" class="btn btn-primary" data-accion="ir-cronograma">Ver cronograma</button></div>
        </div>`);
    } catch (e) {
      error.textContent = e.message;
      error.classList.remove("hidden");
      $("#cal-enviar").disabled = false;
    }
  });
}

$("#crono-contenido").addEventListener("submit", (ev) => {
  if (ev.target.id !== "crono-filtros") return;
  ev.preventDefault();
  CRONO.filtros = { curso: $("#crono-curso").value, asignatura: $("#crono-asignatura").value, docente: $("#crono-docente").value };
  renderCronograma();
});
$("#crono-contenido").addEventListener("click", async (ev) => {
  const boton = ev.target.closest("[data-accion]");
  if (!boton) return;
  const accion = boton.dataset.accion;
  if (accion === "limpiar") {
    CRONO.filtros = { curso: "", asignatura: "", docente: "" };
    renderCronograma();
  } else if (accion === "estado") {
    CRONO.estado = boton.dataset.estado;
    renderCronograma();
  } else if (accion === "mes") {
    CRONO.mes = cambiarMesISO(CRONO.mes, Number(boton.dataset.delta));
    renderCronograma();
    requestAnimationFrame(() => $(`#crono-contenido [data-accion="mes"][data-delta="${boton.dataset.delta}"]`)?.focus());
  } else if (accion === "hoy") {
    CRONO.mes = CRONO.datos.hoy.slice(0, 7) + "-01";
    renderCronograma();
    requestAnimationFrame(() => $("#crono-contenido [data-accion='hoy']")?.focus());
  } else if (accion === "editar") {
    editarDesdeBoton(boton);
  } else if (accion === "subir-calendario") {
    modalSubirCalendario();
  } else if (accion === "plan") {
    await verPlan(boton.dataset.planId);
  } else if (accion === "dia") {
    abrirDia(boton.dataset.fecha);
  }
});
$("#modal-contenido").addEventListener("click", (ev) => {
  const boton = ev.target.closest("[data-accion]");
  if (!boton) return;
  if (boton.dataset.accion === "editar") editarDesdeBoton(boton);
  if (boton.dataset.accion === "cerrar") modalCerrar();
  if (boton.dataset.accion === "ir-cronograma") { modalCerrar(); irVista("cronograma"); }
});
$("#detalle-contenido").addEventListener("click", (ev) => {
  const boton = ev.target.closest("[data-editar-evaluacion]");
  if (boton) editarDesdeBoton(boton);
});
const kpi = (n, t, c, grupo) => `<button type="button" class="kpi ${c} kpi-click" onclick="verKpi('${grupo}')" title="Ver detalle">
  <div class="n">${n}</div><div class="t">${t}</div></button>`;

/* ---------------------------------------------------------------- detalle de KPIs */
async function verKpi(grupo) {
  let planes = [];
  try {
    const d = await api("/api/planificaciones");
    planes = d.planificaciones || [];
  } catch (e) {
    return toast(e.message, "error");
  }
  const esUtp = ME.rol === "utp";
  const grupos = {
    pendientes: {
      titulo: "Planificaciones pendientes de revisión",
      filtro: (p) => p.estado === "enviada",
    },
    observadas: {
      titulo: "Planificaciones con observaciones",
      filtro: (p) => p.estado === "observada",
    },
    aprobadas: {
      titulo: esUtp ? "Planificaciones aprobadas" : "Planificaciones aprobadas o en ejecución",
      filtro: (p) => esUtp ? p.estado === "aprobada"
        : ["aprobada", "en_ejecucion", "cerrada"].includes(p.estado),
    },
    ejecucion: {
      titulo: "Planificaciones en ejecución",
      filtro: (p) => p.estado === "en_ejecucion",
    },
    cerradas: {
      titulo: "Planificaciones cerradas",
      filtro: (p) => p.estado === "cerrada",
    },
    puntaje: {
      titulo: "Puntajes del análisis automático",
      filtro: (p) => p.puntaje != null,
      orden: (a, b) => (b.puntaje || 0) - (a.puntaje || 0),
      nota: "Ordenadas de mayor a menor puntaje.",
    },
    avance: {
      titulo: "Avance de las planificaciones",
      filtro: (p) => esUtp ? ["aprobada", "en_ejecucion", "cerrada"].includes(p.estado)
        : ["aprobada", "en_ejecucion"].includes(p.estado),
      orden: (a, b) => (b.porcentaje_avance || 0) - (a.porcentaje_avance || 0),
      nota: "Ordenadas de mayor a menor avance registrado.",
    },
    mias: {
      titulo: "Mis planificaciones",
      filtro: () => true,
    },
  };
  const cfg = grupos[grupo] || { titulo: "Planificaciones", filtro: () => true };
  let lista = planes.filter(cfg.filtro);
  if (cfg.orden) lista = lista.sort(cfg.orden);

  const detalle = lista.length ? lista.map((p) => `
    <div class="kpi-plan">
      <div class="kpi-plan-top">
        <div><b>${esc(p.asignatura || "—")}</b> <span class="muted">· ${esc(p.curso || "")} · v${p.version}</span></div>
        ${badgeEstado(p.estado)}
      </div>
      <div class="kpi-plan-titulo">${esc(p.nombre_unidad || "Sin nombre de unidad")}</div>
      <div class="kpi-plan-meta">
        <span>👤 ${esc(p.docente_nombre || p.profesor_sistema || "—")}</span>
        <span>📅 ${fechaTxt(p.fecha_inicio)} → ${fechaTxt(p.fecha_cierre)}</span>
        <span>🧮 ${p.puntaje ?? "—"}/100</span>
        <span>📈 ${p.porcentaje_avance || 0}% avance</span>
        <span>${p.cantidad_clases ?? "—"} clases</span>
      </div>
      ${p.mensaje_utp ? `<div class="reco kpi-plan-msg"><b>Mensaje UTP:</b> ${esc(p.mensaje_utp)}</div>` : ""}
      <div class="kpi-plan-acciones">
        <button class="btn btn-outline btn-sm" onclick="modalCerrar(); verPlan(${p.id})">Ver planificación completa →</button>
      </div>
    </div>`).join("") : `<p class="muted" style="padding:16px 0">No hay planificaciones en este grupo.</p>`;

  modalAbrir(`
    <div class="m-head">${esc(cfg.titulo)} <span class="muted">(${lista.length})</span></div>
    <div class="m-body">
      <p class="muted">${cfg.nota ? esc(cfg.nota) : "Detalle de las planificaciones incluidas en este indicador."}</p>
      <div class="kpi-plan-lista">${detalle}</div>
      <div class="m-acciones">
        <button class="btn btn-ghost" onclick="modalCerrar()">Cerrar</button>
      </div>
    </div>`);
}

/* ---------------------------------------------------------------- tabla planificaciones */
function tablaPlanes(planes, compacta = false) {
  if (!planes.length) return `<p class="muted" style="padding:10px">Aún no hay planificaciones. Usa el botón <b>+ Subir documentos</b>.</p>`;
  const filas = planes.map((p) => `
    <tr>
      <td><b>${esc(p.asignatura || "—")}</b><br><span class="muted">${esc(p.curso || "")}</span></td>
      <td>${esc(p.nombre_unidad || "—")}<br><span class="muted">v${p.version} · ${p.cantidad_clases ?? "—"} clases</span></td>
      ${ME.rol === "utp" ? `<td>${esc(p.docente_nombre || p.profesor_sistema || "—")}</td>` : ""}
      <td>${fechaTxt(p.fecha_inicio)} → ${fechaTxt(p.fecha_cierre)}</td>
      <td>${badgeEstado(p.estado)}</td>
      <td><b>${p.puntaje ?? "—"}</b>${p.puntaje != null ? "/100" : ""}</td>
      <td><span class="barra"><div style="width:${p.porcentaje_avance || 0}%"></div></span><span class="pct">${p.porcentaje_avance || 0}%</span></td>
      <td class="td-acciones">
        <button class="btn btn-outline btn-sm" onclick="verPlan(${p.id})">Ver</button>
        ${ME.rol === "utp" ? `<button class="btn btn-outline btn-sm" onclick="verAcciones(${p.id})">Acciones</button>
        <button class="btn btn-rojo btn-sm" onclick="modalEliminar(${p.id})">Eliminar</button>` : ""}
      </td>
    </tr>`).join("");
  return `<table class="tabla">
    <tr><th>Asignatura</th><th>Unidad</th>${ME.rol === "utp" ? "<th>Docente</th>" : ""}<th>Período</th><th>Estado</th><th>Análisis</th><th>Avance</th><th></th></tr>
    ${filas}</table>`;
}

async function renderPlanes() {
  const esUtp = ME.rol === "utp";
  $("#planes-acciones").innerHTML = esUtp
    ? `<button class="btn btn-outline" onclick="revisarBandeja()">📥 Importar desde correo</button>
       <button class="btn btn-primary" onclick="modalSubirDocumentos()">+ Subir documentos</button>`
    : `<button class="btn btn-primary" onclick="modalSubirDocumentos()">+ Subir documentos</button>`;
  document.querySelectorAll("#vista-planes .tab").forEach((t) => {
    const activo = t.dataset.tab === PLANES_TAB;
    t.classList.toggle("activo", activo);
    t.setAttribute("aria-selected", activo ? "true" : "false");
  });
  $("#planes-tab-unidades").classList.toggle("hidden", PLANES_TAB !== "unidades");
  $("#planes-tab-anual").classList.toggle("hidden", PLANES_TAB !== "anual");
  if (PLANES_TAB === "anual") await cargarPlanesAnuales();
  else await cargarPlanes();
}
document.querySelectorAll("#vista-planes .tab").forEach((t) => {
  t.addEventListener("click", () => {
    PLANES_TAB = t.dataset.tab;
    renderPlanes();
  });
});
async function cargarPlanes() {
  const estado = $("#f-estado").value;
  const buscar = $("#f-buscar").value.trim();
  const d = await api("/api/planificaciones" + (estado ? `?estado=${estado}` : ""));
  let planes = d.planificaciones;
  if (buscar) {
    const q = buscar.toLowerCase();
    planes = planes.filter((p) => [p.asignatura, p.curso, p.docente_nombre, p.nombre_unidad, p.profesor_sistema]
      .some((v) => (v || "").toLowerCase().includes(q)));
  }
  $("#planes-lista").innerHTML = tablaPlanes(planes);
}
$("#f-estado").addEventListener("change", cargarPlanes);
$("#f-buscar").addEventListener("input", () => clearTimeout($("#f-buscar")._h) || ($("#f-buscar")._h = setTimeout(cargarPlanes, 250)));

/* ---------------------------------------------------------------- subir */
function modalSubirDocumentos() {
  // Corrección de una planificación observada: va directo al flujo de unidad.
  if (planPrevioId) return modalSubir();
  modalAbrir(`
    <div class="m-head">Subir documentos</div>
    <div class="m-body">
      <p class="muted">Elige qué documento quieres subir.</p>
      <div style="display:grid;gap:10px;margin:12px 0">
        <button type="button" class="btn btn-outline btn-block" id="doc-unidad">📄 Subir planificación de unidad</button>
        <button type="button" class="btn btn-outline btn-block" id="doc-cronograma">🗓️ Subir cronograma (calendario mensual de evaluaciones)</button>
        ${ME.rol === "utp" ? `<button type="button" class="btn btn-outline btn-block" id="doc-anual">📘 Subir planificación anual</button>` : ""}
      </div>
      <div class="m-acciones">
        <button type="button" class="btn btn-ghost" onclick="modalCerrar()">Cancelar</button>
      </div>
    </div>`);
  $("#doc-unidad").addEventListener("click", () => modalSubir());
  $("#doc-cronograma").addEventListener("click", () => modalSubirCalendario());
  if ($("#doc-anual")) $("#doc-anual").addEventListener("click", () => modalSubirPlanAnual());
}
function modalSubir() {
  const esUtp = ME.rol === "utp";
  const actualizando = Boolean(planPrevioId);
  const selUtp = esUtp && !actualizando ? `
    <label for="up-docente">Docente que envía (opcional: para subir en nombre de un profesor)</label>
    <select id="up-docente"><option value="">— Yo mismo / sin asignar —</option></select>
    <div id="up-docente-info" class="muted" style="font-size:12.5px;margin-top:4px"></div>` : "";
  modalAbrir(`
    <div class="m-head">${actualizando ? "Actualizar planificación de unidad" : "Enviar planificación de unidad"}</div>
    <div class="m-body">
      <p class="muted">${actualizando
        ? "Sube el documento corregido de la planificación observada. Se actualizará el registro original con sus objetivos, ruta y evaluaciones; no se creará otra planificación. El sistema volverá a analizarlo y lo dejará pendiente de revisión."
        : "Sube el archivo Word (.docx) o PDF con el formato «Planificación por unidad». El sistema lo leerá y analizará automáticamente. Si ya existe una planificación activa de la misma unidad, la actualizará en lugar de crear otra; si hay varias coincidencias, te pedirá elegir desde la planificación original."}</p>
      ${selUtp}
      <label>Archivo de planificación (.docx o .pdf)</label>
      <input type="file" id="up-archivo" accept=".docx,.pdf">
      <div class="m-acciones">
        <button class="btn btn-ghost" onclick="modalCerrar()">Cancelar</button>
        <button class="btn btn-primary" id="up-enviar">${actualizando ? "Actualizar y analizar" : "Enviar y analizar"}</button>
      </div>
    </div>`);
  if (esUtp && !actualizando) {
    api("/api/usuarios").then((d) => {
      const sel = $("#up-docente");
      const info = $("#up-docente-info");
      const docentes = (d.usuarios || [])
        .filter((u) => u.rol === "profesor" && u.activo)
        .sort((a, b) => a.nombre.localeCompare(b.nombre, "es"));
      docentes.forEach((u) => {
        const asig = u.asignaturas ? ` — ${u.asignaturas}` : "";
        sel.insertAdjacentHTML(
          "beforeend",
          `<option value="${u.id}" data-email="${esc(u.email)}">${esc(u.nombre)}${esc(asig)} (${esc(u.email)})</option>`
        );
      });
      if (!docentes.length) {
        info.textContent = "Aún no hay docentes guardados. Agrégalos en Configuración → Docentes.";
      }
      sel.addEventListener("change", () => {
        const opt = sel.selectedOptions[0];
        const em = opt && opt.dataset ? opt.dataset.email : "";
        info.textContent = em
          ? `Al presionar «Enviar y analizar», se enviará el resultado al email: ${em}`
          : "";
      });
    });
  }
  $("#up-enviar").addEventListener("click", async () => {
    const f = $("#up-archivo").files[0];
    if (!f) return toast("Selecciona el archivo de la planificación", "error");
    const fd = new FormData();
    fd.append("archivo", f);
    const docSel = $("#up-docente") && $("#up-docente").value;
    if (docSel) fd.append("usuario_id", docSel);
    $("#up-enviar").disabled = true;
    try {
      const r = await api(planPrevioId ? `/api/planificaciones/${planPrevioId}/version` : "/api/planificaciones",
        { method: "POST", body: fd });
      modalCerrar();
      planPrevioId = null;
      const seActualizo = actualizando || r.actualizada;
      let msg = seActualizo ? "Planificación actualizada y analizada automáticamente ✔" : "Planificación enviada y analizada automáticamente ✔";
      if (r.email_docente) {
        msg += r.email_docente.estado === "enviada"
          ? ` · Email enviado a ${r.email_docente.destino}`
          : r.email_docente.estado === "outbox"
            ? ` · Email guardado en outbox para ${r.email_docente.destino}`
            : ` · No se pudo enviar el email (${r.email_docente.detalle})`;
      }
      toast(msg, "ok");
      PLAN_ACTUAL = r.planificacion;
      irVista("detalle");
    } catch (e) {
      toast(e.message, "error");
      $("#up-enviar").disabled = false;
    }
  });
}
let planPrevioId = null;
let PLANES_TAB = "unidades";

/* ---------------------------------------------------------------- plan anual */
function renderBloquesCobertura(bloques) {
  if (!bloques || !bloques.length) return `<p class="muted">Sin observaciones.</p>`;
  const etiqueta = { ok: "Correcto", alerta: "Revisar", info: "Info" };
  return bloques.map((b) => `
    <div class="cob-bloque cob-${esc(b.estado)}">
      <div class="cob-titulo"><span class="cob-etiqueta">${etiqueta[b.estado] || "Info"}</span>${esc(b.titulo)}</div>
      <ul>${(b.detalles || []).map((d) => `<li>${esc(d)}</li>`).join("")}</ul>
    </div>`).join("");
}

function tablaPlanesAnuales(planes, bases) {
  const aviso = (bases && bases.disponible)
    ? `<p class="muted" style="padding:8px 10px 0">Bases Curriculares MINEDUC: ${bases.asignaturas} asignaturas/nivel · ${bases.oa} OA · generadas el ${esc(bases.generado_en || "")}.</p>`
    : `<p class="muted" style="padding:8px 10px 0">Aún no hay catálogo de Bases Curriculares. Ejecuta <code>python scripts/importar_bases.py</code>.</p>`;
  if (!planes.length) {
    return `${aviso}<p class="muted" style="padding:10px">Aún no hay planes anuales. Usa <b>+ Subir documentos → Planificación anual</b>.</p>`;
  }
  const filas = planes.map((p) => {
    const d = p.datos || {};
    const diag = d.diagnostico || {};
    const rango = (diag.rango_semanas || []).length
      ? `semanas ${diag.rango_semanas[0]}–${diag.rango_semanas[1]}` : "—";
    return `<tr>
      <td><b>${esc(d.asignatura || p.asignatura || "—")}</b><br><span class="muted">${esc((d.cursos || []).join(", "))}</span></td>
      <td>${d.anio || "—"}</td>
      <td>${(d.unidades || []).length} unidades</td>
      <td>${esc(rango)}</td>
      <td>${diag.oa_total ?? "—"} OA</td>
      <td>${fechaHora(p.actualizado_en)}</td>
      <td class="td-acciones">
        <button class="btn btn-outline btn-sm" onclick="verPlanAnual(${p.id})">Ver</button>
        ${ME.rol === "utp" ? `<a class="btn btn-outline btn-sm" href="/api/planes-anuales/${p.id}/archivo" download>⬇</a>
        <button class="btn btn-rojo btn-sm" onclick="eliminarPlanAnual(${p.id})">Eliminar</button>` : ""}
      </td>
    </tr>`;
  }).join("");
  return `${aviso}<table class="tabla">
    <tr><th>Asignatura</th><th>Año</th><th>Unidades</th><th>Período</th><th>OA</th><th>Actualizado</th><th></th></tr>
    ${filas}</table>`;
}

async function cargarPlanesAnuales() {
  const cont = $("#planes-anuales-lista");
  if (!cont) return;
  try {
    const d = await api("/api/planes-anuales");
    cont.innerHTML = tablaPlanesAnuales(d.planes || [], d.bases || {});
  } catch (e) {
    cont.innerHTML = `<p class="muted" style="padding:10px">No se pudieron cargar los planes anuales: ${esc(e.message)}</p>`;
  }
}

async function verPlanAnual(id) {
  try {
    const d = await api(`/api/planes-anuales/${id}`);
    const p = d.plan_anual;
    const datos = p.datos || {};
    const ev = p.evaluacion || {};
    const unidades = (datos.unidades || []).map((u) => `
      <div class="cob-bloque cob-info">
        <div class="cob-titulo">${esc(u.nombre)} <span class="muted">· semanas ${u.semana_inicio ?? "—"}–${u.semana_fin ?? "—"}</span></div>
        <ul class="oa-lista">
          ${(u.oas || []).map((o) => `<li><b>OA ${o.numero}</b>${o.eje ? ` <span class="muted">(${esc(o.eje)})</span>` : ""}: ${esc(o.descripcion)}</li>`).join("") || "<li>Sin OA declarados.</li>"}
        </ul>
      </div>`).join("");
    const cob = p.cobertura_unidades || [];
    modalAbrir(`
      <div class="m-head">Plan anual · ${esc(datos.asignatura || "—")}</div>
      <div class="m-body">
        <p class="muted">${esc((datos.cursos || []).join(", "))} · ${datos.anio || ""} · ${(datos.unidades || []).length} unidades</p>
        <h4>Evaluación del plan anual</h4>
        ${renderBloquesCobertura(ev.bloques)}
        <h4>Unidades del plan anual</h4>
        <div class="preview-anual">${unidades || "<p class='muted'>Sin unidades.</p>"}</div>
        <h4>Unidades del colegio comparadas con este plan</h4>
        ${cob.length ? `<div class="tabla-wrap"><table class="tabla">
          <tr><th>Unidad</th><th>Curso</th><th>Docente</th><th>Estado</th></tr>
          ${cob.map((c) => `<tr><td>${esc(c.unidad)}</td><td>${esc(c.curso)}</td><td>${esc(c.docente)}</td>
            <td>${c.estado === "coherente"
              ? `<span class="badge b-aprobada">Coherente</span>`
              : `<span class="badge b-observada">${c.alertas} ${c.alertas === 1 ? "punto" : "puntos"} por revisar</span>`}</td></tr>`).join("")}
        </table></div>` : `<p class="muted">Todavía no hay planificaciones de unidad de esta asignatura.</p>`}
        <div class="m-acciones">
          <a class="btn btn-outline" href="/api/planes-anuales/${p.id}/archivo" download>⬇ Archivo original</a>
          <button class="btn btn-ghost" onclick="modalCerrar()">Cerrar</button>
        </div>
      </div>`);
  } catch (e) {
    toast(e.message, "error");
  }
}

function modalSubirPlanAnual() {
  if (ME.rol !== "utp") return toast("Solo el equipo UTP puede subir el plan anual", "error");
  modalAbrir(`
    <div class="m-head">Subir planificación anual</div>
    <div class="m-body">
      <p class="muted">Sube el plan anual Word (.docx) del colegio. El sistema leerá unidades, OA y semanas, y lo comparará con las Bases Curriculares del MINEDUC. Verás una previsualización antes de guardarlo.</p>
      <label for="anual-archivo">Plan anual (.docx)</label>
      <input type="file" id="anual-archivo" accept=".docx">
      <div id="anual-error" class="crono-error hidden" role="alert"></div>
      <div class="m-acciones">
        <button class="btn btn-ghost" onclick="modalCerrar()">Cancelar</button>
        <button class="btn btn-primary" id="anual-previsualizar">Leer y previsualizar</button>
      </div>
    </div>`);
  $("#anual-previsualizar").addEventListener("click", async () => {
    const f = $("#anual-archivo").files[0];
    const err = $("#anual-error");
    err.classList.add("hidden");
    if (!f) return toast("Selecciona el plan anual en Word (.docx)", "error");
    const fd = new FormData();
    fd.append("archivo", f, f.name);
    $("#anual-previsualizar").disabled = true;
    try {
      const r = await api("/api/planes-anuales/previsualizar", { method: "POST", body: fd });
      mostrarPreviewAnual(r);
    } catch (e) {
      err.textContent = e.message;
      err.classList.remove("hidden");
      $("#anual-previsualizar").disabled = false;
    }
  });
}

function mostrarPreviewAnual(r) {
  const d = r.datos || {};
  const ev = r.evaluacion || {};
  const unidades = (d.unidades || []).map((u) => `
    <div class="cob-bloque cob-info">
      <div class="cob-titulo">${esc(u.nombre)} <span class="muted">· semanas ${u.semana_inicio ?? "—"}–${u.semana_fin ?? "—"}</span></div>
      <div class="muted" style="font-size:13px">OA: ${(u.oas || []).map((o) => "OA " + o.numero).join(", ") || "—"}</div>
    </div>`).join("");
  modalAbrir(`
    <div class="m-head">Previsualizar plan anual</div>
    <div class="m-body">
      <p><b>${esc(d.asignatura || "—")}</b> · ${esc((d.cursos || []).join(", "))} · ${d.anio || ""}</p>
      <p class="muted">Revisa que la lectura sea correcta antes de guardar. Si algo no calza, ajusta el documento y vuelve a subirlo.</p>
      <h4>Unidades detectadas</h4>
      <div class="preview-anual">${unidades || "<p class='muted'>Sin unidades.</p>"}</div>
      <h4>Evaluación automática</h4>
      ${renderBloquesCobertura(ev.bloques)}
      <div class="m-acciones">
        <button class="btn btn-ghost" onclick="modalSubirPlanAnual()">Volver a subir</button>
        <button class="btn btn-primary" id="anual-guardar">Guardar plan anual</button>
      </div>
    </div>`);
  $("#anual-guardar").addEventListener("click", async () => {
    $("#anual-guardar").disabled = true;
    try {
      const res = await api("/api/planes-anuales", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: r.token }),
      });
      modalCerrar();
      toast(res.actualizado ? "Plan anual actualizado ✔" : "Plan anual guardado ✔", "ok");
      PLANES_TAB = "anual";
      await renderPlanes();
    } catch (e) {
      toast(e.message, "error");
      $("#anual-guardar").disabled = false;
    }
  });
}

async function eliminarPlanAnual(id) {
  if (!confirm("¿Eliminar este plan anual? Las planificaciones de unidad no se borran.")) return;
  try {
    await api(`/api/planes-anuales/${id}/eliminar`, { method: "POST", body: "{}" });
    toast("Plan anual eliminado", "ok");
    await cargarPlanesAnuales();
  } catch (e) {
    toast(e.message, "error");
  }
}

function seccionCobertura(p) {
  const c = p.cobertura;
  if (!c) return "";
  if (!c.disponible) {
    return `<div class="card"><h3>Coherencia con el plan anual</h3>
      <p class="muted">${esc(c.motivo || "Sin plan anual cargado para esta asignatura y curso.")}</p></div>`;
  }
  const badge = c.estado === "coherente"
    ? `<span class="badge b-aprobada">Coherente</span>`
    : `<span class="badge b-observada">${c.alertas} ${c.alertas === 1 ? "punto" : "puntos"} por revisar</span>`;
  return `<div class="card">
    <h3>Coherencia con el plan anual ${badge}</h3>
    <p class="muted">Plan anual: ${esc((c.plan_anual || {}).asignatura || "—")} ·
      ${esc(((c.plan_anual || {}).cursos || []).join(", "))} · ${(c.plan_anual || {}).anio || ""}</p>
    ${renderBloquesCobertura(c.bloques)}
  </div>`;
}

/* ---------------------------------------------------------------- detalle */
async function verPlan(id) {
  const d = await api("/api/planificaciones/" + id);
  PLAN_ACTUAL = d.planificacion;
  DETALLE_TAB = ME && ME.rol === "utp" ? "analisis" : "revision";
  irVista("detalle");
}

function iconoHallazgo(estado) {
  return {
    ok: '<span class="hallazgo-ico ico-ok" aria-label="OK">✓</span>',
    alerta: '<span class="hallazgo-ico ico-alerta" aria-label="Alerta">⚠</span>',
    critico: '<span class="hallazgo-ico ico-critico" aria-label="Crítico">✕</span>',
    info: '<span class="hallazgo-ico ico-info" aria-label="Info">i</span>',
  }[estado] || '<span class="hallazgo-ico ico-info">i</span>';
}

function tarjetaObservacionesSistema(a, p, esUtp) {
  const sugerencias = (a && a.sugerencias) || [];
  const alertas = ((a && a.criterios) || []).filter((c) => c.estado === "alerta" || c.estado === "critico");
  const hayObs = sugerencias.length > 0 || alertas.length > 0;
  return `<div class="card hallazgos-card">
    <h3>Observaciones del sistema</h3>
    ${p.mensaje_utp ? `<div class="reco" style="margin:8px 0 14px"><b>Último mensaje de UTP:</b><br>${esc(p.mensaje_utp)}</div>` : ""}
    ${hayObs ? `
      ${alertas.length ? `
        <p class="muted" style="margin-bottom:8px">Aspectos detectados para revisar antes de aprobar:</p>
        <div class="hallazgo-lista" style="margin-bottom:16px">
          ${alertas.map((c) => `
            <div class="hallazgo-item">
              ${iconoHallazgo(c.estado)}
              <div>
                <div class="hallazgo-tit">${esc(c.titulo)}</div>
                <div class="hallazgo-desc">${esc(c.mensaje)}${c.sugerencia ? `<br><span class="hallazgo-sug">→ ${esc(c.sugerencia)}</span>` : ""}</div>
              </div>
            </div>`).join("")}
        </div>` : ""}
      ${sugerencias.length ? `
        <h3 class="hallazgos-sub">Sugerencias pedagógicas adicionales</h3>
        <div class="hallazgo-lista">
          ${sugerencias.map((s) => `
            <div class="hallazgo-item">
              ${iconoHallazgo("info")}
              <div>
                <div class="hallazgo-tit">${esc(s.titulo)}</div>
                <div class="hallazgo-desc">${esc(s.detalle)}</div>
              </div>
            </div>`).join("")}
        </div>` : ""}` : `<p class="muted">No se detectaron observaciones pendientes en esta planificación.</p>`}
    ${esUtp && ["enviada", "en_analisis", "observada"].includes(p.estado) ? `
      <div style="margin-top:18px;display:flex;gap:10px;flex-wrap:wrap">
        <button type="button" class="btn btn-ambar btn-sm" onclick="modalDecidir(${p.id}, 'observar')">✉ Solicitar retroalimentación</button>
        <button type="button" class="btn btn-outline btn-sm" onclick="reanalizar(${p.id})">🔄 Reanalizar</button>
      </div>` : ""}
  </div>`;
}

function tarjetaCoherenciaDetalle(p, a) {
  const cob = seccionCobertura(p);
  const cohCriterio = ((a && a.criterios) || []).find((c) => c.id === "coherencia" || /coherencia/i.test(c.titulo || ""));
  const oaBasales = (p.oa_basales || []).map((o) => `<span class="badge b-info">OA ${o}</span>`).join(" ") || "—";
  const oat = (p.oat || []).map((o) => `<span class="badge b-info">OAT ${o}</span>`).join(" ") || "—";
  return `${cob || `<div class="card hallazgos-card"><h3>Coherencia con el plan anual</h3>
    <p class="muted">Aún no hay un plan anual vinculado a esta asignatura y curso. Puedes cargarlo en <b>Planificaciones → Planes anuales</b>.</p></div>`}
    <div class="card hallazgos-card">
      <h3>Coherencia interna de la unidad</h3>
      <div class="meta-line" style="margin:6px 0 12px">
        <span><b>OA basales declarados:</b> ${oaBasales}</span>
        <span><b>OAT declarados:</b> ${oat}</span>
      </div>
      ${cohCriterio ? `
        <div class="hallazgo-item">
          ${iconoHallazgo(cohCriterio.estado)}
          <div>
            <div class="hallazgo-tit">${esc(cohCriterio.titulo)}</div>
            <div class="hallazgo-desc">${esc(cohCriterio.mensaje)}${cohCriterio.sugerencia ? `<br>${esc(cohCriterio.sugerencia)}` : ""}</div>
          </div>
        </div>` : `<p class="muted">Ejecuta un análisis para verificar la coherencia entre OA de la ruta y OA basales.</p>`}
    </div>`;
}

async function renderDetalle() {
  const p = PLAN_ACTUAL;
  if (!p) return irVista("planes");
  const esUtp = ME.rol === "utp";
  const esDueno = p.usuario_id === ME.id || esUtp;
  const a = p.analisis;

  let acciones = `
    <a class="btn btn-outline btn-sm" href="/api/planificaciones/${p.id}/archivo" download>⬇ Archivo original</a>`;
  if (esUtp) {
    acciones += `
      <button class="btn btn-outline btn-sm" onclick="reanalizar(${p.id})">🔄 Reanalizar</button>
      <button class="btn btn-outline btn-sm" onclick="modalEditar(${p.id})">✏️ Editar campos</button>`;
    if (["enviada", "en_analisis", "observada"].includes(p.estado)) {
      acciones += `<button class="btn btn-primary btn-sm" onclick="planPrevioId=${p.id}; modalSubir()">↻ Subir corrección</button>`;
    }
    if (["enviada", "en_analisis", "observada"].includes(p.estado)) {
      acciones += `
        <button class="btn btn-verde btn-sm" onclick="modalDecidir(${p.id}, 'aprobar')">✔ Aprobar</button>
        <button class="btn btn-ambar btn-sm" onclick="modalDecidir(${p.id}, 'observar')">✉ Solicitar retroalimentación</button>`;
    }
    if (["en_ejecucion", "aprobada"].includes(p.estado)) {
      acciones += `<button class="btn btn-ghost btn-sm" onclick="cerrarUnidad(${p.id})">Cerrar unidad</button>`;
    }
  } else if (esDueno) {
    if (["enviada", "en_analisis", "observada"].includes(p.estado)) {
      acciones += `<button class="btn btn-primary btn-sm" onclick="planPrevioId=${p.id}; modalSubir()">↻ Enviar nueva versión</button>`;
    }
    if (["aprobada", "en_ejecucion"].includes(p.estado)) {
      acciones += `<span class="badge b-en_ejecucion" style="margin-left:6px">Puedes registrar avance abajo</span>`;
    }
  }

  $("#detalle-acciones").innerHTML = acciones;

  const ruta = p.ruta || [];
  const ejec = new Set(p.filas_ejecutadas || []);
  const puedeMarcar = esDueno && ["aprobada", "en_ejecucion", "cerrada"].includes(p.estado) && ruta.length > 0;

  // Tabla completa de ruta. Para UTP queda oculta por defecto: primero ve la recomendación.
  const seccionRutaCompleta = ruta.length ? `
    <div id="ruta-completa-wrap" class="card" style="display:${esUtp ? "none" : "block"};">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
        <h3>Ruta de aprendizaje completa (${ruta.length} clases)</h3>
        ${esUtp ? `<button class="btn btn-ghost btn-sm" onclick="toggleRutaCompleta(false)">← Ocultar</button>` : ""}
      </div>
      <div class="tabla-wrap" style="max-height:480px; overflow:auto">
      <table class="tabla tabla-ruta">
        <tr>
          ${puedeMarcar ? '<th class="col-check">✔</th>' : ""}
          <th>#</th><th>Eje-OA</th><th>Objetivo / meta de la clase</th><th>Habilidades</th>
          <th>Indicadores de evaluación</th><th>Adecuación</th><th>Páginas</th>
        </tr>
        ${ruta.map((f, i) => `
          <tr>
            ${puedeMarcar ? `<td class="col-check"><input type="checkbox" class="chk-clase" data-i="${i}" ${ejec.has(i) ? "checked" : ""} ${p.estado === "cerrada" ? "disabled" : ""}></td>` : ""}
            <td>${i + 1}</td>
            <td><b>${esc(f.oa_texto || (f.oa || []).map((o) => "OA " + o).join(", "))}</b></td>
            <td class="obj-txt">${esc(f.objetivo || "—")}</td>
            <td class="obj-txt">${esc(f.habilidades || "—")}</td>
            <td class="obj-txt">${esc(f.indicadores || "—")}</td>
            <td class="obj-txt">${esc(f.adecuacion || "—")}</td>
            <td>${esc(f.paginas || "—")}</td>
          </tr>`).join("")}
      </table>
      </div>
    </div>` : "";

  const seccionRuta = esUtp ? panelRecomendacionUTP(p) + seccionRutaCompleta : seccionRutaCompleta;

  window.toggleRutaCompleta = function(mostrar) {
    const wrap = document.getElementById("ruta-completa-wrap");
    if (wrap) wrap.style.display = mostrar ? "block" : "none";
  };
  window.toggleAnalisis = function() {
    DETALLE_TAB = "analisis";
    renderDetalle();
  };

  const evs = p.evaluaciones || [];
  const hoyDetalle = CRONO.datos?.hoy || isoDePartes(new Date().getFullYear(), new Date().getMonth() + 1, new Date().getDate());
  const estadoDetalle = (e) => e.realizada ? "realizada" : !e.fecha ? "sin_fecha" : e.fecha < hoyDetalle ? "vencida" : e.fecha === hoyDetalle ? "hoy" : "programada";
  const seccionEvals = `
    <div class="card">
      <h3>Evaluaciones de la unidad</h3>
      <p class="muted">Confirma la fecha y registra si cada evaluación fue realizada. La fecha sugerida no se guarda como confirmada automáticamente.</p>
      ${evs.length ? `<div class="tabla-wrap"><table class="tabla"><thead><tr><th scope="col">Tipo</th><th scope="col">OA evaluados</th><th scope="col">Instrumento</th><th scope="col">Procedimiento</th><th scope="col">Fecha</th><th scope="col">Estado</th><th scope="col"></th></tr></thead><tbody>
        ${evs.map((e) => `<tr><td>${esc(e.tipo || "—")}</td>
          <td>${(e.oa_evaluados || []).map((o) => `<span class="badge b-info">OA ${o}</span>`).join(" ") || "—"}</td>
          <td>${esc(e.instrumento || "—")}</td><td class="obj-txt">${esc(e.procedimiento || "—")}</td>
          <td>${fechaTxt(e.fecha)}${!e.fecha && e.fecha_sugerida ? `<br><span class="crono-sugerencia">Sugerida: ${fechaTxt(e.fecha_sugerida)}</span>` : ""}</td>
          <td>${badgeEvaluacion(estadoDetalle(e))}</td>
          <td class="td-acciones"><button type="button" class="btn btn-outline btn-sm" data-editar-evaluacion data-plan-id="${p.id}" data-evaluacion-id="${esc(e.id)}">Programar</button></td></tr>`).join("")}
      </tbody></table></div>` : `<p class="muted">Sin evaluaciones registradas.</p>`}
    </div>`;

  const seccionMeta = `
    <div class="card">
      <div class="meta-line">
        <span><b>Unidad:</b> ${esc(p.nombre_unidad || "—")}</span>
        <span><b>Asignatura:</b> ${esc(p.asignatura || "—")}</span>
        <span><b>Curso:</b> ${esc(p.curso || "—")}</span>
        <span><b>Docente:</b> ${esc(p.docente_nombre || "—")}</span>
        <span><b>Período:</b> ${fechaTxt(p.fecha_inicio)} → ${fechaTxt(p.fecha_cierre)}</span>
        <span><b>Clases:</b> ${p.cantidad_clases ?? "—"}</span>
        <span><b>Versión:</b> v${p.version}</span>
        <span>${badgeEstado(p.estado)}</span>
      </div>
      ${p.mensaje_utp ? `<div class="reco" style="margin-top:10px"><b>Mensaje de UTP:</b><br>${esc(p.mensaje_utp)}</div>` : ""}
    </div>`;

  const seccionHistorial = `
    <div class="card">
      <h3>Historial</h3>
      <ul class="historial">
        ${(p.historial || []).map((h) => `
          <li><b>${esc(h.evento)}</b> ${esc(h.detalle || "")}<br>
            <span class="fecha">${fechaHora(h.creado_en)} · ${esc(h.actor || "")}</span></li>`).join("")}
      </ul>
    </div>`;

  const tabs = [
    ["revision", "Revisión y Ruta de Aprendizaje ›"],
    ["analisis", "Análisis Automático"],
    ["coherencia", "Coherencia con el plan anual"],
    ["observaciones", "Observaciones del sistema"],
  ];

  let panelHtml = "";
  if (DETALLE_TAB === "analisis") {
    panelHtml = a
      ? tarjetaAnalisis(a)
      : `<div class="card hallazgos-card"><h3>Resumen de Hallazgos</h3><p class="muted">Sin análisis aún.</p></div>`;
  } else if (DETALLE_TAB === "coherencia") {
    panelHtml = tarjetaCoherenciaDetalle(p, a);
  } else if (DETALLE_TAB === "observaciones") {
    panelHtml = tarjetaObservacionesSistema(a, p, esUtp);
  } else {
    panelHtml = `${seccionMeta}${seccionRuta}${seccionEvals}${seccionHistorial}`;
  }

  $("#detalle-contenido").innerHTML = `
    <div class="det-tabs" role="tablist" aria-label="Secciones de la planificación">
      ${tabs.map(([id, label]) => `
        <button type="button" role="tab" aria-selected="${DETALLE_TAB === id}" class="det-tab${DETALLE_TAB === id ? " activo" : ""}" data-det-tab="${id}">${label}</button>
      `).join("")}
    </div>
    <div id="det-tab-panel">${panelHtml}</div>`;

  document.querySelectorAll(".det-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      DETALLE_TAB = btn.dataset.detTab;
      renderDetalle();
    });
  });

  if (puedeMarcar) {
    document.querySelectorAll(".chk-clase").forEach((chk) => {
      chk.addEventListener("change", () => guardarAvance(p.id));
    });
  }
}

async function verAcciones(id) {
  const d = await api("/api/planificaciones/" + id);
  PLAN_ACTUAL = d.planificacion;
  irVista("revision");
}

async function modalEliminar(id) {
  let p;
  try {
    const d = await api("/api/planificaciones/" + id);
    p = d.planificacion;
  } catch (e) {
    return toast(e.message, "error");
  }
  modalAbrir(`
    <div class="m-head">Eliminar planificación</div>
    <div class="m-body">
      <p><b>${esc(p.nombre_unidad || "Sin nombre de unidad")}</b><br>
        <span class="muted">${esc(p.asignatura || "—")} · ${esc(p.docente_nombre || p.profesor_sistema || "—")}</span></p>
      <p class="muted">Se eliminarán definitivamente el registro, su historial, las revisiones y el archivo actual.
        Esta acción no se puede deshacer.</p>
      <div class="m-acciones">
        <button class="btn btn-ghost" onclick="modalCerrar()">Cancelar</button>
        <button class="btn btn-rojo" id="del-confirmar">Eliminar definitivamente</button>
      </div>
    </div>`);
  $("#del-confirmar").addEventListener("click", async () => {
    $("#del-confirmar").disabled = true;
    try {
      await api(`/api/planificaciones/${id}/eliminar`, { json: {} });
      modalCerrar();
      if (PLAN_ACTUAL && PLAN_ACTUAL.id === id) PLAN_ACTUAL = null;
      toast("Planificación eliminada", "ok");
      irVista("planes");
    } catch (e) {
      toast(e.message, "error");
      $("#del-confirmar").disabled = false;
    }
  });
}

function renderRevision() {
  const p = PLAN_ACTUAL;
  if (!p) return irVista("planes");
  const revs = p.revisiones || {};
  const total = REVISION_TIPOS.length;
  const aprobados = REVISION_TIPOS.filter((r) => (revs[r.tipo] || {}).estado === "aprobado").length;
  const revisados = REVISION_TIPOS.filter((r) => ["aprobado", "no_aprobado"].includes((revs[r.tipo] || {}).estado)).length;

  $("#revision-contenido").innerHTML = `
    <div class="card">
      <div class="meta-line">
        <span><b>Unidad:</b> ${esc(p.nombre_unidad || "—")}</span>
        <span><b>Asignatura:</b> ${esc(p.asignatura || "—")}</span>
        <span><b>Curso:</b> ${esc(p.curso || "—")}</span>
        <span><b>Docente:</b> ${esc(p.docente_nombre || "—")}</span>
        <span><b>Período:</b> ${fechaTxt(p.fecha_inicio)} → ${fechaTxt(p.fecha_cierre)}</span>
        <span>${badgeEstado(p.estado)}</span>
      </div>
    </div>
    <div class="card rev-resumen">
      <div>
        <h3 style="margin-bottom:4px">Revisión de acciones</h3>
        <p class="muted">Registra si cada instancia fue aprobada, realizada o no por la jefatura UTP. Los cambios se guardan automáticamente.</p>
      </div>
      <div class="rev-contador">
        <div class="n">${aprobados}/${total}</div>
        <div class="t">Aprobadas / realizadas</div>
        <span class="muted">${revisados} de ${total} revisadas</span>
      </div>
    </div>
    <div class="rev-grid">
      ${REVISION_TIPOS.map((r) => {
        const rev = revs[r.tipo] || { estado: "pendiente" };
        const estado = {
          pendiente: ["Pendiente", "b-cerrada"],
          aprobado: [r.okTxt || "Aprobado por jefe UTP", "b-ok"],
          no_aprobado: [r.noTxt || "No aprobado por jefe UTP", "b-critico"],
        }[rev.estado] || REVISION_ESTADOS.pendiente;
        return `<div class="card rev-card">
          <div class="rev-card-head">
            <div class="rev-icono">${r.icono}</div>
            <div>
              <h3>${r.titulo}</h3>
              <p class="muted">${r.desc}</p>
            </div>
          </div>
          <div class="rev-estado">
            <span class="badge ${estado[1]}" id="rev-badge-${r.tipo}">${estado[0]}</span>
            ${rev.actualizado_en ? `<span class="muted">Actualizado ${fechaHora(rev.actualizado_en)}${rev.actualizado_por ? " · " + esc(rev.actualizado_por) : ""}</span>` : ""}
          </div>
          <label>Resultado de la revisión</label>
          <select class="rev-select" onchange="guardarRevision(${p.id}, '${r.tipo}', this.value)">
            <option value="pendiente" ${rev.estado === "pendiente" ? "selected" : ""}>Pendiente</option>
            <option value="aprobado" ${rev.estado === "aprobado" ? "selected" : ""}>${r.okTxt || "Aprobado por jefe UTP"}</option>
            <option value="no_aprobado" ${rev.estado === "no_aprobado" ? "selected" : ""}>${r.noTxt || "No aprobado por jefe UTP"}</option>
          </select>
        </div>`;
      }).join("")}
    </div>`;
}

async function guardarRevision(pid, tipo, estado) {
  try {
    const r = await api(`/api/planificaciones/${pid}/revision`, { json: { tipo, estado } });
    PLAN_ACTUAL.revisiones = r.revisiones;
    renderRevision();
    toast("Revisión actualizada ✔", "ok");
  } catch (e) {
    toast(e.message, "error");
  }
}

const REVISION_TIPOS = [
  { tipo: "presencial", icono: "👤", titulo: "Revisión presencial",
    desc: "Acompañamiento y observación directa de la clase, coherencia con la planificación y clima de aula." },
  { tipo: "cuadernos", icono: "📓", titulo: "Cuadernos",
    desc: "Revisión de cuadernos y evidencias de aprendizaje de los estudiantes." },
  { tipo: "libro_clases", icono: "📘", titulo: "Libro de clases",
    desc: "Control de firmas, contenidos registrados y cumplimiento del calendario escolar." },
  { tipo: "clases", icono: "🗓️", titulo: "Clases realizadas",
    desc: "Verifica que las clases planificadas se hayan realizado efectivamente según el calendario de la unidad.",
    okTxt: "Clases realizadas", noTxt: "Clases no realizadas" },
  { tipo: "evaluaciones", icono: "📝", titulo: "Evaluaciones realizadas",
    desc: "Verifica que las evaluaciones planificadas se hayan aplicado y registrado en los plazos previstos.",
    okTxt: "Evaluaciones realizadas", noTxt: "Evaluaciones no realizadas" },
];
const REVISION_ESTADOS = {
  pendiente: ["Pendiente", "b-cerrada"],
  aprobado: ["Aprobado por jefe UTP", "b-ok"],
  no_aprobado: ["No aprobado por jefe UTP", "b-critico"],
};

function panelRecomendacionUTP(p) {
  const ruta = p.ruta || [];
  const a = p.analisis;
  const oa = p.oa_basales || [];
  const oat = p.oat || [];
  const evs = p.evaluaciones || [];
  const clases = p.cantidad_clases ?? 0;

  const estadoAnalisis = a
    ? `El análisis automático está disponible con <b>${a.puntaje}/100</b>. ${esc(a.recomendacion_txt)}`
    : `El sistema <b>aún no ha analizado</b> esta planificación. Esta recomendación se muestra antes del análisis automático y del despliegue de la ruta clase a clase.`;

  const items = [
    {
      ok: oa.length > 0,
      titulo: "Objetivos de Aprendizaje (OA)",
      detalle: oa.length
        ? `Declarados: ${oa.map((o) => "OA " + o).join(", ")}. Verifica que correspondan al nivel y asignatura en las Bases Curriculares MINEDUC.`
        : "No se observan OA basales declarados. La unidad debe declarar los OA de las Bases Curriculares que abordará.",
    },
    {
      ok: oat.length > 0,
      titulo: "Objetivos de Aprendizaje Transversales (OAT)",
      detalle: oat.length
        ? `Declarados: ${oat.map((o) => "OAT " + o).join(", ")}. Revisa que se integren de forma coherente con la unidad.`
        : "No se observan OAT. El formato solicita explicitar los OAT trabajados en la unidad.",
    },
    {
      ok: ruta.length > 0,
      titulo: "Ruta de aprendizaje y cobertura",
      detalle: ruta.length
        ? `${ruta.length} clases planificadas${clases ? ` de ${clases} declaradas` : ""}. Revisa que cada clase tenga OA, objetivo, habilidades e indicadores.`
        : "La planificación no registra clases en la ruta de aprendizaje.",
    },
    {
      ok: evs.length > 0,
      titulo: "Evaluación de los aprendizajes",
      detalle: evs.length
        ? `${evs.length} evaluación(es) registradas. Verifica que los OA evaluados coincidan con los OA basales y que exista evaluación formativa.`
        : "No se registran instrumentos ni procedimientos de evaluación de la unidad.",
    },
    {
      ok: null,
      titulo: "Adecuaciones e inclusión (DUA)",
      detalle: "Revisa si las clases declaran adecuaciones curriculares para estudiantes que las requieran.",
    },
  ];

  return `<div class="card reco-utp">
    <div class="reco-utp-head">
      <div>
        <span class="badge b-info">Recomendación para jefatura UTP</span>
        <h3 style="margin:8px 0 2px">Revisión previa a la ruta de aprendizaje</h3>
        <p class="muted">Criterios alineados con las Bases Curriculares del MINEDUC. La decisión final es de UTP.</p>
      </div>
      ${ruta.length ? `<button class="btn btn-outline btn-sm" onclick="toggleRutaCompleta(true)">Ver ruta completa (${ruta.length} clases)</button>` : ""}
    </div>
    <div class="reco">${estadoAnalisis}</div>
    <ul class="checklist-utp">
      ${items.map((it) => `
        <li class="${it.ok === true ? "ok" : it.ok === false ? "pending" : ""}">
          <span class="check-dot">${it.ok === true ? "✔" : it.ok === false ? "!" : "•"}</span>
          <div><b>${it.titulo}</b><br><span class="muted">${esc(it.detalle)}</span></div>
        </li>`).join("")}
    </ul>
    <p class="muted" style="margin-top:10px">La ruta clase a clase se mantiene oculta hasta que la solicites. Usa <b>Ver ruta completa</b> o el panel de análisis automático para profundizar.</p>
  </div>`;
}

function tarjetaAnalisis(a) {
  const cls = a.puntaje >= 85 ? "score-bueno" : a.puntaje >= 55 ? "score-medio" : "score-malo";
  const reco = {
    aprobar: ["Sugerencia: aprobar", "b-ok"],
    ajustes_menores: ["Aprobable con ajustes menores", "b-alerta"],
    solicitar_retroalimentacion: ["Sugerencia: solicitar retroalimentación", "b-critico"],
  }[a.recomendacion] || [a.recomendacion, "b-info"];
  return `<div class="card hallazgos-card">
    <h3>Resumen de Hallazgos</h3>
    <div class="score-box">
      <div class="score ${cls}">${a.puntaje}<span class="score-max">/100</span></div>
      <span class="badge ${reco[1]}">${reco[0]}</span>
    </div>
    <div class="hallazgo-lista">
      ${a.criterios.map((c) => `
        <div class="hallazgo-item">
          ${iconoHallazgo(c.estado)}
          <div>
            <div class="hallazgo-tit">${esc(c.titulo)}</div>
            <div class="hallazgo-desc">${esc(c.mensaje)}${c.sugerencia ? ` <span class="hallazgo-sug">${esc(c.sugerencia)}</span>` : ""}</div>
          </div>
        </div>`).join("")}
    </div>
    ${(a.sugerencias || []).length ? `<h3 class="hallazgos-sub">Observaciones del sistema</h3>
      <div class="hallazgo-lista">
        ${a.sugerencias.map((s) => `
          <div class="hallazgo-item">
            ${iconoHallazgo("info")}
            <div>
              <div class="hallazgo-tit">${esc(s.titulo)}</div>
              <div class="hallazgo-desc">${esc(s.detalle)}</div>
            </div>
          </div>`).join("")}
      </div>` : ""}
  </div>`;
}

async function guardarAvance(pid) {
  const marcadas = [...document.querySelectorAll(".chk-clase:checked")].map((c) => +c.dataset.i);
  const r = await api(`/api/planificaciones/${pid}/avance`, { json: { ejecutadas: marcadas } });
  toast(`Avance guardado: ${r.porcentaje_avance}%`, "ok");
  const barra = document.querySelector(".vista-head .muted");
  PLAN_ACTUAL.porcentaje_avance = r.porcentaje_avance;
  PLAN_ACTUAL.estado = r.estado;
  PLAN_ACTUAL.filas_ejecutadas = r.filas_ejecutadas;
}

async function reanalizar(pid) {
  try {
    const r = await api(`/api/planificaciones/${pid}/analizar`, { json: {} });
    PLAN_ACTUAL = r.planificacion || PLAN_ACTUAL;
    toast("Reanálisis listo: " + r.analisis.puntaje + "/100", "ok");
    renderDetalle();
  } catch (e) { toast(e.message, "error"); }
}

async function cerrarUnidad(pid) {
  if (!confirm("¿Cerrar esta unidad? Se marcará como finalizada.")) return;
  await api(`/api/planificaciones/${pid}/cerrar`, { json: {} });
  toast("Unidad cerrada", "ok");
  verPlan(pid);
}

function modalDecidir(pid, accion) {
  const esAprobar = accion === "aprobar";
  const p = PLAN_ACTUAL || {};
  let mensajeCompleto = p.mensaje_sugerido || "";
  let bloquesSugeridos = p.bloques_sugeridos || "";
  const textoPrevia = (modo) => {
    if (modo === "propio") return "No se agregará texto del sistema: se enviará solo tu mensaje.";
    if (modo === "sistema") return mensajeCompleto;
    return bloquesSugeridos || mensajeCompleto;
  };
  const cuerpoMensaje = esAprobar
    ? `<label for="dec-mensaje">Mensaje para el docente (opcional)</label>
       <textarea id="dec-mensaje" placeholder="Ej.: Aprobada. Buen trabajo con la ruta de aprendizaje…"></textarea>`
    : `<div class="modo-mensaje" role="radiogroup" aria-label="Tipo de mensaje">
         <label><input type="radio" name="dec-modo" value="combinado" checked>
           Combinar mi mensaje con las sugerencias del sistema</label>
         <label><input type="radio" name="dec-modo" value="propio">
           Enviar solo mi mensaje</label>
         <label><input type="radio" name="dec-modo" value="sistema">
           Enviar solo el mensaje del sistema</label>
       </div>
       <label for="dec-mensaje">Mi mensaje para el docente</label>
       <textarea id="dec-mensaje" placeholder="Ej.: Revisa las fechas de la unidad y agrega una evaluación formativa…"></textarea>
       <details class="preview-sistema" open>
         <summary>Mensaje que agregará el sistema (revísalo antes de enviar)</summary>
         <pre id="dec-preview">${esc(textoPrevia("combinado") || "Aún no hay análisis disponible para esta planificación.")}</pre>
       </details>`;

  modalAbrir(`
    <div class="m-head">${esAprobar ? "Aprobar planificación" : "Enviar retroalimentación al docente"}</div>
    <div class="m-body">
      <p class="muted">${esAprobar
        ? "Se marcará como aprobada y se enviará el correo al docente seleccionado."
        : "La planificación volverá al docente con los ajustes que debe realizar. Revisa el mensaje antes de enviarlo."}</p>
      <label for="dec-docente">Docente destinatario</label>
      <select id="dec-docente"><option value="">Cargando docentes…</option></select>
      <div id="dec-email-info" class="muted" style="font-size:12.5px;margin-top:4px"></div>
      ${cuerpoMensaje}
      <div class="m-acciones">
        <button class="btn btn-ghost" onclick="modalCerrar()">Cancelar</button>
        <button class="btn ${esAprobar ? "btn-verde" : "btn-ambar"}" id="dec-enviar">${esAprobar ? "Aprobar y notificar" : "Enviar retroalimentación"}</button>
      </div>
    </div>`);

  if (!esAprobar) {
    const radios = document.querySelectorAll('input[name="dec-modo"]');
    const ta = $("#dec-mensaje");
    const sincronizar = () => {
      const modo = (document.querySelector('input[name="dec-modo"]:checked') || {}).value;
      const soloSistema = modo === "sistema";
      ta.disabled = soloSistema;
      ta.placeholder = soloSistema
        ? "No se enviará tu mensaje: solo las sugerencias del sistema."
        : "Ej.: Revisa las fechas de la unidad y agrega una evaluación formativa…";
      const pre = $("#dec-preview");
      if (pre) pre.textContent = textoPrevia(modo) || "Aún no hay análisis disponible para esta planificación.";
    };
    radios.forEach((r) => r.addEventListener("change", sincronizar));
    sincronizar();

    if (!mensajeCompleto) {
      api(`/api/planificaciones/${pid}`).then((d) => {
        const plan = d.planificacion || {};
        mensajeCompleto = plan.mensaje_sugerido || "";
        bloquesSugeridos = plan.bloques_sugeridos || "";
        sincronizar();
      }).catch(() => {});
    }
  }

  api("/api/usuarios").then((d) => {
    const sel = $("#dec-docente");
    const info = $("#dec-email-info");
    if (!sel) return;
    const docentes = (d.usuarios || [])
      .filter((u) => u.rol === "profesor" && u.activo)
      .sort((a, b) => a.nombre.localeCompare(b.nombre, "es"));
    const dueñoEsProfesor = docentes.some((u) => u.id === p.usuario_id);
    sel.innerHTML = `<option value="">— Selecciona el docente destinatario —</option>`
      + docentes.map((u) => {
        const asig = u.asignaturas ? ` — ${u.asignaturas}` : "";
        const selected = u.id === p.usuario_id ? " selected" : "";
        return `<option value="${u.id}" data-email="${esc(u.email)}"${selected}>${esc(u.nombre)}${esc(asig)} (${esc(u.email)})</option>`;
      }).join("");

    const actualizarInfo = () => {
      const opt = sel.selectedOptions[0];
      const em = opt && opt.dataset ? opt.dataset.email : "";
      if (em) {
        info.textContent = `Se enviará el correo al email del docente: ${em}`;
      } else if (!docentes.length) {
        info.textContent = "No hay docentes guardados. Agrégalos primero en Configuración.";
      } else if (!dueñoEsProfesor) {
        info.textContent = "Esta planificación no tiene docente asignado. Selecciona uno para enviarle el correo.";
      } else {
        info.textContent = "";
      }
    };
    actualizarInfo();
    sel.addEventListener("change", actualizarInfo);
  }).catch(() => {});

  $("#dec-enviar").addEventListener("click", async () => {
    const docenteId = ($("#dec-docente") && $("#dec-docente").value) || "";
    const mensaje = $("#dec-mensaje").value.trim();
    const modo = esAprobar ? "" : ((document.querySelector('input[name="dec-modo"]:checked') || {}).value || "combinado");
    if (!docenteId) return toast("Selecciona el docente destinatario para enviar el correo", "error");
    if (!esAprobar && modo !== "sistema" && !mensaje) {
      return toast("Escribe tu mensaje o elige enviar solo el mensaje del sistema", "error");
    }
    $("#dec-enviar").disabled = true;
    try {
      const r = await api(`/api/planificaciones/${pid}/decidir`, {
        json: { accion, mensaje, usuario_id: Number(docenteId), ...(esAprobar ? {} : { modo }) },
      });
      modalCerrar();
      const dest = r.email.destino ? ` a ${r.email.destino}` : "";
      toast(r.email.estado === "enviada" ? `Decisión registrada y correo enviado${dest} ✔`
        : r.email.estado === "outbox" ? `Decisión registrada; el correo${dest} quedó en data/outbox (sin SMTP)`
        : "Decisión registrada; el correo no pudo enviarse (" + r.email.detalle + ")", "ok");
      verPlan(pid);
    } catch (e) {
      toast(e.message, "error");
      $("#dec-enviar").disabled = false;
    }
  });
}

function modalEditar(pid) {
  const p = PLAN_ACTUAL;
  modalAbrir(`
    <div class="m-head">Editar campos y reanalizar</div>
    <div class="m-body">
      <p class="muted">Corrige campos mal leídos del archivo. Al guardar se ejecuta un nuevo análisis automático.</p>
      <label for="ed-usuario">Docente asignado (email para notificaciones)</label>
      <select id="ed-usuario"><option value="">— Mantener actual —</option></select>
      <label>Asignatura</label><input id="ed-asignatura" value="${esc(p.asignatura || "")}">
      <label>Curso</label><input id="ed-curso" value="${esc(p.curso || "")}">
      <label>Docente</label><input id="ed-docente" value="${esc(p.docente_nombre || "")}">
      <label>Nombre de unidad</label><input id="ed-unidad" value="${esc(p.nombre_unidad || "")}">
      <label>Fecha inicio (YYYY-MM-DD)</label><input id="ed-fi" value="${esc((p.fecha_inicio || "").slice(0, 10))}">
      <label>Fecha cierre (YYYY-MM-DD)</label><input id="ed-fc" value="${esc((p.fecha_cierre || "").slice(0, 10))}">
      <label>Cantidad de clases</label><input id="ed-clases" type="number" min="1" value="${p.cantidad_clases ?? ""}">
      <label>OA basales (números separados por coma)</label><input id="ed-oa" value="${(p.oa_basales || []).join(", ")}">
      <label>OAT (números separados por coma)</label><input id="ed-oat" value="${(p.oat || []).join(", ")}">
      <div class="m-acciones">
        <button class="btn btn-ghost" onclick="modalCerrar()">Cancelar</button>
        <button class="btn btn-primary" id="ed-guardar">Guardar y reanalizar</button>
      </div>
    </div>`);
  api("/api/usuarios").then((d) => {
    const sel = $("#ed-usuario");
    if (!sel) return;
    (d.usuarios || [])
      .filter((u) => u.rol === "profesor" && u.activo)
      .sort((a, b) => a.nombre.localeCompare(b.nombre, "es"))
      .forEach((u) => {
        const selAttr = u.id === p.usuario_id ? " selected" : "";
        sel.insertAdjacentHTML(
          "beforeend",
          `<option value="${u.id}"${selAttr}>${esc(u.nombre)} (${esc(u.email)})</option>`
        );
      });
  }).catch(() => {});
  $("#ed-guardar").addEventListener("click", async () => {
    const nums = (s) => s.split(/[,\s]+/).map((x) => parseInt(x, 10)).filter((n) => n > 0);
    const cuerpo = {
      asignatura: $("#ed-asignatura").value, curso: $("#ed-curso").value,
      docente_nombre: $("#ed-docente").value, nombre_unidad: $("#ed-unidad").value,
      fecha_inicio: $("#ed-fi").value, fecha_cierre: $("#ed-fc").value,
      cantidad_clases: parseInt($("#ed-clases").value, 10) || 0,
      oa_basales: nums($("#ed-oa").value), oat: nums($("#ed-oat").value),
    };
    const uSel = $("#ed-usuario") && $("#ed-usuario").value;
    if (uSel) cuerpo.usuario_id = Number(uSel);
    try {
      const r = await api(`/api/planificaciones/${pid}/editar`, { json: cuerpo });
      PLAN_ACTUAL = r.planificacion;
      modalCerrar();
      toast("Campos guardados y reanalizados ✔", "ok");
      renderDetalle();
    } catch (e) { toast(e.message, "error"); }
  });
}

/* ---------------------------------------------------------------- profesores */
async function renderProfesores() {
  const d = await api("/api/usuarios");
  $("#usuarios-lista").innerHTML = `<table class="tabla">
    <tr><th>Nombre</th><th>Email</th><th>Rol</th><th>Asignaturas</th><th>Estado</th><th class="td-acciones"></th></tr>
    ${d.usuarios.map((u) => `
      <tr>
        <td><b>${esc(u.nombre)}</b></td><td>${esc(u.email)}</td>
        <td>${u.rol === "utp" ? '<span class="badge b-info">UTP</span>' : "Docente"}</td>
        <td>${esc(u.asignaturas || "—")}</td>
        <td>${u.activo ? '<span class="badge b-ok">Activo</span>' : '<span class="badge b-cerrada">Inactivo</span>'}</td>
        <td class="td-acciones"><button class="btn btn-outline btn-sm" onclick="formUsuario(${u.id})">Editar</button></td>
      </tr>`).join("")}
  </table>`;
}

async function formUsuario(id) {
  const d = await api("/api/usuarios");
  const u = d.usuarios.find((x) => x.id === id) || { nombre: "", email: "", rol: "profesor", asignaturas: "", activo: 1 };
  modalAbrir(`
    <div class="m-head">${id ? "Editar usuario" : "Nuevo usuario"}</div>
    <div class="m-body">
      <p class="muted">El <b>correo electrónico</b> es donde el sistema envía aprobaciones y retroalimentación.
        Si usas importación por casilla (IMAP), este debe ser el correo desde el que el docente envía sus planificaciones.</p>
      <label>Nombre completo</label><input id="us-nombre" value="${esc(u.nombre)}">
      <label>Email</label><input id="us-email" type="email" value="${esc(u.email)}">
      <label>Rol</label>
      <select id="us-rol"><option value="profesor" ${u.rol === "profesor" ? "selected" : ""}>Profesor</option>
        <option value="utp" ${u.rol === "utp" ? "selected" : ""}>Jefe/jefa UTP</option></select>
      <label>Asignaturas (informativo)</label><input id="us-asig" value="${esc(u.asignaturas || "")}">
      <label>${id ? "Nueva contraseña (dejar en blanco para no cambiar)" : "Contraseña (opcional para docentes)"}</label>
      <input id="us-pass" type="password" autocomplete="new-password">
      <label>Estado</label>
      <select id="us-activo"><option value="1" ${u.activo ? "selected" : ""}>Activo</option>
        <option value="0" ${!u.activo ? "selected" : ""}>Inactivo</option></select>
      <div class="m-acciones">
        <button class="btn btn-ghost" onclick="modalCerrar()">Cancelar</button>
        <button class="btn btn-primary" id="us-guardar">Guardar</button>
      </div>
    </div>`);
  $("#us-guardar").addEventListener("click", async () => {
    const cuerpo = {
      nombre: $("#us-nombre").value.trim(), email: $("#us-email").value.trim(),
      rol: $("#us-rol").value, asignaturas: $("#us-asig").value,
      activo: parseInt($("#us-activo").value, 10),
    };
    if ($("#us-pass").value) cuerpo.password = $("#us-pass").value;
    try {
      if (id) await api("/api/usuarios/" + id, { json: cuerpo });
      else await api("/api/usuarios", { json: cuerpo });
      modalCerrar();
      toast("Usuario guardado ✔", "ok");
      renderProfesores();
    } catch (e) { toast(e.message, "error"); }
  });
}

/* ---------------------------------------------------------------- correos */
async function renderCorreos() {
  const d = await api("/api/notificaciones");
  const estadoBadge = (e) => ({
    enviada: '<span class="badge b-ok">enviada</span>',
    outbox: '<span class="badge b-alerta">en outbox (sin SMTP)</span>',
    error: '<span class="badge b-critico">error</span>',
    pendiente: '<span class="badge b-info">pendiente</span>',
  }[e] || e);
  $("#correos-lista").innerHTML = d.notificaciones.length ? `<table class="tabla">
    <tr><th>Fecha</th><th>Destino</th><th>Asunto</th><th>Estado</th><th class="td-acciones"></th></tr>
    ${d.notificaciones.map((n) => `
      <tr>
        <td>${fechaHora(n.creado_en)}</td>
        <td>${esc(n.destino)}</td>
        <td>${esc(n.asunto)}<br><span class="muted">${esc(n.asignatura || "")} ${esc(n.nombre_unidad || "")}</span></td>
        <td>${estadoBadge(n.estado)}${n.detalle ? `<br><span class="muted" style="font-size:11.5px">${esc(n.detalle)}</span>` : ""}</td>
        <td class="td-acciones"><button class="btn btn-outline btn-sm" onclick="reenviar(${n.id})">↻ Reenviar</button></td>
      </tr>`).join("")}
  </table>` : `<p class="muted" style="padding:10px">Sin correos aún.</p>`;
}

async function reenviar(nid) {
  try {
    const r = await api("/api/notificaciones/" + nid + "/reenviar", { json: {} });
    toast(r.estado === "enviada" ? "Correo reenviado ✔" : "Resultado: " + r.detalle, "ok");
    renderCorreos();
  } catch (e) { toast(e.message, "error"); }
}

async function revisarBandeja() {
  toast("Revisando casilla de correo UTP…");
  try {
    const r = await api("/api/bandeja", { json: {} });
    const det = r.importadas.map((i) => `${i.archivo} (${i.puntaje}/100)`).join(", ") || "ninguna";
    toast(`Casilla revisada: ${r.correos_revisados} correos, ${r.importadas.length} planificación(es) importada(s): ${det}`, "ok");
    if (r.sin_coincidencia.length) {
      console.warn("Sin coincidencia:", r.sin_coincidencia);
      toast(`⚠ ${r.sin_coincidencia.length} adjunto(s) sin docente registrado (revisa la consola o Regístralos primero)`, "error");
    }
    if (VISTA === "planes" || VISTA === "panel") irVista("planes");
  } catch (e) { toast(e.message, "error"); }
}

/* ---------------------------------------------------------------- config */
async function renderConfig() {
  const [d, du] = await Promise.all([api("/api/config"), api("/api/usuarios")]);
  const c = d.config;
  let docentes = (du.usuarios || []).filter((u) => u.rol === "profesor" && u.activo);
  let docEditId = 0;
  const utpNombre = c.utp_nombre || ME.nombre || "Jefa/jefe UTP";
  const utpEmail = c.utp_email || ME.email || "";
  const smtpRemitente = c.smtp.from || c.smtp.usuario || "sin configurar";
  $("#config-contenido").innerHTML = `
    <div class="cfg-grid">
      <div class="card">
        <h3>👤 Jefe/a de UTP</h3>
        <p class="muted">Configura el nombre y correo oficial del Jefe/a de UTP. Recibe los avisos del sistema
          y aparece como dirección de respuesta (<code>Reply-To</code>) para los docentes.
          Cuenta SMTP saliente actual: <b>${esc(smtpRemitente)}</b>.</p>
        <label>Nombre del Jefe/a de UTP</label>
        <input id="cfg-utp-nombre" value="${esc(utpNombre)}">
        <label>Email del Jefe/a de UTP</label>
        <input id="cfg-utp-email" type="email" value="${esc(utpEmail)}" placeholder="utp@colegio.cl">
      </div>
      <div class="card">
        <h3>👩‍🏫 Docentes (nombre, asignaturas y email)</h3>
        <p class="muted">Guarda aquí a los docentes para seleccionarlos al subir su planificación en
          <b>Planificaciones</b> y enviarles automáticamente el análisis por email.</p>
        <label>Nombre del docente</label>
        <input id="cfg-doc-nombre" type="text" placeholder="Ej.: María Pérez">
        <label>Asignatura o asignaturas</label>
        <input id="cfg-doc-asignaturas" type="text" placeholder="Ej.: Lenguaje y Comunicación, Historia">
        <label>Email del docente</label>
        <input id="cfg-doc-email" type="email" placeholder="docente@colegio.cl">
        <div style="display:flex;gap:8px;margin-top:12px">
          <button class="btn btn-primary" id="cfg-doc-guardar" type="button">💾 Guardar docente</button>
          <button class="btn btn-ghost hidden" id="cfg-doc-cancelar" type="button">Cancelar</button>
        </div>
        <div id="cfg-doc-lista" style="margin-top:14px"></div>
      </div>
      <div class="card">
        <h3>📧 Correo saliente (SMTP) — avisos a profesores</h3>
        <p class="muted">Se usa para enviar aprobaciones y retroalimentación al email registrado de cada docente.</p>
        <p class="muted"><b>Para evitar spam:</b> usa en <b>Usuario</b> y <b>Remitente</b> la misma casilla del dominio del colegio,
          y asegúrate de que ese dominio tenga <b>SPF, DKIM y DMARC</b>. Las cuentas Gmail/Outlook personales
          suelen caer en spam; en ese caso conviene una API con dominio verificado (Brevo/Resend).</p>
        <label>Servidor SMTP (ej. smtp.colegio.cl)</label><input id="cfg-smtp-host" value="${esc(c.smtp.host || "")}">
        <label>Puerto</label><input id="cfg-smtp-port" value="${esc(c.smtp.port || 587)}">
        <label>Usuario</label><input id="cfg-smtp-user" value="${esc(c.smtp.usuario || "")}">
        <label>Contraseña</label><input id="cfg-smtp-pass" type="password" placeholder="${esc(c.smtp.password || "")}">
        <label>Remitente (From)</label><input id="cfg-smtp-from" value="${esc(c.smtp.from || "")}">
        <label style="margin-top:10px"><input type="checkbox" id="cfg-smtp-tls" ${c.smtp.tls ? "checked" : ""}> Usar STARTTLS</label>
      </div>
      <div class="card">
        <h3>🔑 API de correo — envío automático sin SMTP</h3>
        <p class="muted">Alternativa a Gmail/SMTP: el sistema envía por HTTPS usando una API key.
          Recomendado: <b>Brevo</b> (permite verificar el remitente y enviar a los docentes).</p>
        <label>Proveedor</label>
        <select id="cfg-api-proveedor">
          <option value="" ${!c.api_email.proveedor ? "selected" : ""}>— No usar API —</option>
          <option value="brevo" ${c.api_email.proveedor === "brevo" ? "selected" : ""}>Brevo</option>
          <option value="resend" ${c.api_email.proveedor === "resend" ? "selected" : ""}>Resend</option>
        </select>
        <label>API key</label>
        <input id="cfg-api-key" type="password" placeholder="${esc(c.api_email.api_key || "Pega aquí tu API key")}">
        <label>Correo remitente verificado</label>
        <input id="cfg-api-remitente" value="${esc(c.api_email.remitente || "")}">
        <label>Nombre del remitente</label>
        <input id="cfg-api-nombre" value="${esc(c.api_email.nombre || "PlanCurric")}">
      </div>
      <div class="card">
        <h3>📥 Casilla de entrada (IMAP) — importar planificaciones</h3>
        <p class="muted">La casilla donde los profesores envían sus planificaciones. El sistema importa los adjuntos
          .docx/.pdf y los asocia al docente cuyo <b>email registrado</b> coincida con el remitente.</p>
        <label>Servidor IMAP (ej. mail.colegio.cl)</label><input id="cfg-imap-host" value="${esc(c.imap.host || "")}">
        <label>Puerto</label><input id="cfg-imap-port" value="${esc(c.imap.port || 993)}">
        <label>Usuario</label><input id="cfg-imap-user" value="${esc(c.imap.usuario || "")}">
        <label>Contraseña</label><input id="cfg-imap-pass" type="password" placeholder="${esc(c.imap.password || "")}">
        <label>Carpeta</label><input id="cfg-imap-carpeta" value="${esc(c.imap.carpeta || "INBOX")}">
      </div>
      <div class="card">
        <h3>🏫 Colegio y plantillas</h3>
        <label>Nombre del colegio</label><input id="cfg-colegio" value="${esc(c.colegio || "")}">
        <label>Asunto aprobación</label><input id="cfg-as-aprob" value="${esc(c.asunto_aprobacion || "")}">
        <label>Asunto retroalimentación</label><input id="cfg-as-obs" value="${esc(c.asunto_observaciones || "")}">
        <label>Firma de los correos</label><input id="cfg-firma" value="${esc(c.firma || "")}">
        <label>Puerto del sistema</label><input id="cfg-puerto" value="${esc(c.puerto || 8765)}">
      </div>
      <div class="card">
        <h3>💾 Guardar configuración</h3>
        <p class="muted">Sin SMTP ni API, los correos se guardan en <code>data/outbox/*.eml</code>. El cambio de puerto se
          aplica al reiniciar el servidor.</p>
        <button class="btn btn-primary" id="cfg-guardar">💾 Guardar configuración</button>
      </div>
    </div>`;

  function limpiarFormDocente() {
    docEditId = 0;
    $("#cfg-doc-nombre").value = "";
    $("#cfg-doc-asignaturas").value = "";
    $("#cfg-doc-email").value = "";
    $("#cfg-doc-guardar").textContent = "💾 Guardar docente";
    $("#cfg-doc-cancelar").classList.add("hidden");
  }

  function pintarDocentesConfig() {
    const cont = $("#cfg-doc-lista");
    if (!docentes.length) {
      cont.innerHTML = `<p class="muted">No hay docentes guardados aún.</p>`;
      return;
    }
    cont.innerHTML = `<div class="tabla-wrap"><table class="tabla">
      <tr><th>Docente</th><th>Asignatura(s)</th><th>Email</th><th class="td-acciones"></th></tr>
      ${docentes.map((doc) => `
        <tr>
          <td><b>${esc(doc.nombre)}</b></td>
          <td>${esc(doc.asignaturas || "—")}</td>
          <td>${esc(doc.email)}</td>
          <td class="td-acciones" style="white-space:nowrap">
            <button type="button" class="btn btn-outline btn-sm" data-doc-edit="${doc.id}">Editar</button>
            <button type="button" class="btn btn-ghost btn-sm" data-doc-del="${doc.id}">Quitar</button>
          </td>
        </tr>`).join("")}
    </table></div>`;

    cont.querySelectorAll("[data-doc-edit]").forEach((btn) => btn.addEventListener("click", () => {
      const doc = docentes.find((x) => x.id === Number(btn.dataset.docEdit));
      if (!doc) return;
      docEditId = doc.id;
      $("#cfg-doc-nombre").value = doc.nombre || "";
      $("#cfg-doc-asignaturas").value = doc.asignaturas || "";
      $("#cfg-doc-email").value = doc.email || "";
      $("#cfg-doc-guardar").textContent = "💾 Actualizar docente";
      $("#cfg-doc-cancelar").classList.remove("hidden");
    }));

    cont.querySelectorAll("[data-doc-del]").forEach((btn) => btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.docDel);
      const doc = docentes.find((x) => x.id === id);
      if (!doc || !confirm(`¿Quitar a ${doc.nombre} de la lista de docentes activos?`)) return;
      try {
        await api("/api/usuarios/" + id, { json: { activo: 0 } });
        if (docEditId === id) limpiarFormDocente();
        const refresco = await api("/api/usuarios");
        docentes = (refresco.usuarios || []).filter((u) => u.rol === "profesor" && u.activo);
        pintarDocentesConfig();
        toast("Docente quitado de la lista activa", "ok");
      } catch (e) { toast(e.message, "error"); }
    }));
  }

  pintarDocentesConfig();
  $("#cfg-doc-cancelar").addEventListener("click", limpiarFormDocente);

  $("#cfg-doc-guardar").addEventListener("click", async () => {
    const nombre = $("#cfg-doc-nombre").value.trim();
    const asignaturas = $("#cfg-doc-asignaturas").value.trim();
    const email = $("#cfg-doc-email").value.trim();
    if (!nombre || !email) return toast("Indica el nombre y el email del docente", "error");
    $("#cfg-doc-guardar").disabled = true;
    try {
      if (docEditId) {
        await api("/api/usuarios/" + docEditId, { json: { nombre, asignaturas, email, activo: 1 } });
      } else {
        await api("/api/usuarios", { json: { nombre, asignaturas, email, rol: "profesor" } });
      }
      const refresco = await api("/api/usuarios");
      docentes = (refresco.usuarios || []).filter((u) => u.rol === "profesor" && u.activo);
      limpiarFormDocente();
      pintarDocentesConfig();
      toast("Docente guardado ✔", "ok");
    } catch (e) {
      toast(e.message, "error");
    } finally {
      $("#cfg-doc-guardar").disabled = false;
    }
  });

  $("#cfg-guardar").addEventListener("click", async () => {
    try {
      const cuerpo = {
        utp_nombre: $("#cfg-utp-nombre").value.trim(),
        utp_email: $("#cfg-utp-email").value.trim(),
        colegio: $("#cfg-colegio").value,
        puerto: parseInt($("#cfg-puerto").value, 10) || 8765,
        asunto_aprobacion: $("#cfg-as-aprob").value,
        asunto_observaciones: $("#cfg-as-obs").value,
        firma: $("#cfg-firma").value,
        smtp: { host: $("#cfg-smtp-host").value, port: parseInt($("#cfg-smtp-port").value, 10) || 587,
                usuario: $("#cfg-smtp-user").value, from: $("#cfg-smtp-from").value, tls: $("#cfg-smtp-tls").checked },
        imap: { host: $("#cfg-imap-host").value, port: parseInt($("#cfg-imap-port").value, 10) || 993,
                usuario: $("#cfg-imap-user").value, carpeta: $("#cfg-imap-carpeta").value || "INBOX" },
        api_email: { proveedor: $("#cfg-api-proveedor").value, remitente: $("#cfg-api-remitente").value.trim(),
                     nombre: $("#cfg-api-nombre").value.trim() || "PlanCurric" },
      };
      if ($("#cfg-smtp-pass").value) cuerpo.smtp.password = $("#cfg-smtp-pass").value;
      if ($("#cfg-imap-pass").value) cuerpo.imap.password = $("#cfg-imap-pass").value;
      if ($("#cfg-api-key").value) cuerpo.api_email.api_key = $("#cfg-api-key").value.trim();
      const resp = await api("/api/config", { json: cuerpo });
      if (resp.utp_usuario) {
        if (resp.utp_usuario.nombre) {
          ME.nombre = resp.utp_usuario.nombre;
          $("#side-nombre").textContent = ME.nombre;
        }
        if (resp.utp_usuario.email) ME.email = resp.utp_usuario.email;
      }
      toast("Configuración guardada ✔", "ok");
    } catch (e) { toast(e.message, "error"); }
  });
}

/* ---------------------------------------------------------------- arranque */
(async () => {
  try {
    const me = await api("/api/me");
    ME = me.usuario;
    mostrarApp();
  } catch {
    mostrarLogin();
  }
})();