"use strict";
/* Pruebas sin navegador del vínculo entre calendarios mensuales y cronograma. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
const origen = fs.readFileSync(path.join(root, "web", "app.js"), "utf8");

function elemento(extra = {}) {
  return {
    innerHTML: "", value: "", checked: false, disabled: false, files: [],
    classList: { add() {}, remove() {}, toggle() {} },
    addEventListener() {}, setAttribute() {}, insertAdjacentHTML() {},
    showModal() {}, close() {}, focus() {},
    ...extra,
  };
}

function contexto() {
  const elementos = new Map();
  const documento = {
    querySelector(selector) {
      if (!elementos.has(selector)) elementos.set(selector, elemento());
      return elementos.get(selector);
    },
    querySelectorAll() { return []; },
  };
  const ctx = {
    console, setTimeout, clearTimeout, FormData,
    document: documento,
    fetch: async () => { throw new Error("sin red en la prueba"); },
  };
  vm.createContext(ctx);
  vm.runInContext(origen, ctx, { filename: "web/app.js" });
  return { ctx, elementos };
}

async function ejecutarPrueba(run) {
  try { await run(); return true; } catch (error) { return error; }
}

(async () => {
  const pruebas = [];
  pruebas.push(["renderiza calendarios con su propio identificador", async () => {
    const { ctx, elementos } = contexto();
    vm.runInContext(`
      ME = { rol: "utp" };
      CRONO.datos = {
        hoy: "2026-11-29", cursos: [], asignaturas: [], docentes: [],
        evaluaciones: [
          { origen: "planificacion", plan_id: 3, calendario_id: null, evaluacion_id: "plan-1", fecha: "2026-11-30", curso: "4° básico", asignatura: "Matemáticas", docente: "Docente", planificacion: "Unidad 1", tipo: "Sumativa", instrumento: "Prueba", estado: "proxima", dias_restantes: 1, realizada: false },
          { origen: "calendario", plan_id: null, calendario_id: 7, evaluacion_id: "cal-1", fecha: "2026-11-30", curso: "4° básico", asignatura: "Matemáticas", docente: "Docente", planificacion: "Calendario 2026-11", tipo: "Evaluación", instrumento: "Prueba", estado: "proxima", dias_restantes: 1, realizada: false }
        ]
      };
      CRONO.mes = "2026-11-01"; CRONO.estado = "todas";
      renderCronograma();
    `, ctx);
    const html = elementos.get("#crono-contenido").innerHTML;
    assert.match(html, /data-calendario-id="7"/);
    assert.match(html, /data-plan-id="3"/);
    assert.equal((html.match(/data-accion="plan"/g) || []).length, 1);
    ctx.abrirDia("2026-11-30");
    assert.match(elementos.get("#modal-contenido").innerHTML, /data-calendario-id="7"/);
  }]);

  pruebas.push(["edita una evaluación de calendario por su endpoint", async () => {
    const { ctx, elementos } = contexto();
    let enviar;
    elementos.set("#form-editar-evaluacion", elemento({ addEventListener(_tipo, fn) { enviar = fn; } }));
    elementos.set("#eval-fecha", elemento({ value: "2026-12-02" }));
    elementos.set("#eval-realizada", elemento({ checked: true }));
    let peticion;
    vm.runInContext(`
      ME = { rol: "utp" };
      CRONO.datos = { hoy: "2026-11-29", evaluaciones: [{ origen: "calendario", plan_id: null, calendario_id: 7, evaluacion_id: "cal-1", fecha: "2026-11-30", curso: "4° básico", asignatura: "Matemáticas", planificacion: "Calendario 2026-11", tipo: "Evaluación", instrumento: "Prueba", estado: "proxima", realizada: false }] };
    `, ctx);
    ctx.api = async (ruta, opciones) => { peticion = { ruta, opciones }; return { evaluacion: {} }; };
    ctx.cargarCronograma = async () => {};
    ctx.editarEvaluacion(null, "cal-1", "7");
    assert.equal(typeof enviar, "function");
    await enviar({ preventDefault() {} });
    assert.equal(peticion.ruta, "/api/calendarios/7/evaluacion");
    assert.equal(peticion.opciones.json.evaluacion_id, "cal-1");
    assert.equal(peticion.opciones.json.fecha, "2026-12-02");
    assert.equal(peticion.opciones.json.realizada, true);
  }]);

  pruebas.push(["sube un calendario mensual con docente obligatorio para UTP", async () => {
    const { ctx, elementos } = contexto();
    let enviar;
    const select = elemento({ value: "9", insertAdjacentHTML(_lugar, html) { this.innerHTML += html; } });
    elementos.set("#up-docente", select);
    elementos.set("#cal-archivo", elemento({ files: [new Blob(["contenido"], { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" })] }));
    elementos.get("#cal-archivo").files[0].name = "calendario.docx";
    elementos.set("#form-subir-calendario", elemento({ addEventListener(_tipo, fn) { enviar = fn; } }));
    const peticiones = [];
    vm.runInContext(`ME = { rol: "utp" };`, ctx);
    ctx.api = async (ruta, opciones) => {
      peticiones.push({ ruta, opciones });
      if (ruta === "/api/usuarios") return { usuarios: [{ id: 9, rol: "profesor", activo: true, nombre: "Docente", email: "docente@example.cl" }] };
      return { actualizada: false, calendario: { id: 7, mes: "2026-11", curso: "4° básico", evaluaciones: [{}, {}] }, advertencias: [] };
    };
    ctx.cargarCronograma = async () => {};
    ctx.modalSubirCalendario();
    const html = elementos.get("#modal-contenido").innerHTML;
    assert.match(html, /action="\/api\/calendarios" method="POST"/);
    assert.match(html, /id="up-docente"[^>]*\brequired\b/);
    assert.match(html, /id="cal-archivo"[^>]*\brequired\b/);
    assert.match(html, /accept="\.docx"/);
    await Promise.resolve();
    assert.match(select.innerHTML, /value="9"/);
    assert.equal(vm.runInContext('$("#cal-archivo").files.length', ctx), 1);
    await enviar({ preventDefault() {} });
    const subida = peticiones.find((p) => p.ruta === "/api/calendarios");
    assert.ok(subida);
    assert.equal(subida.opciones.method, "POST");
    assert.equal(subida.opciones.body.get("docente_id"), "9");
    assert.equal(subida.opciones.body.get("archivo").name, "calendario.docx");
    assert.match(elementos.get("#modal-contenido").innerHTML, /2 evaluaciones/);
  }]);

  let fallos = 0;
  for (const [nombre, prueba] of pruebas) {
    const resultado = await ejecutarPrueba(prueba);
    if (resultado === true) console.log(`OK: ${nombre}`);
    else { fallos += 1; console.error(`FALLO: ${nombre}\n${resultado.stack || resultado}`); }
  }
  if (fallos) process.exitCode = 1;
})();
