"use strict";
/* Verifica que las fechas de origen no confiable se escapen antes de innerHTML. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
const origen = fs.readFileSync(path.join(root, "web", "app.js"), "utf8");
const elemento = {
  addEventListener() {},
  classList: { add() {}, remove() {}, toggle() {} },
  setAttribute() {},
};
const contexto = {
  console,
  setTimeout,
  clearTimeout,
  document: {
    querySelector() { return elemento; },
    querySelectorAll() { return []; },
  },
  fetch: async () => { throw new Error("sin red en la prueba"); },
};
vm.createContext(contexto);
vm.runInContext(origen, contexto, { filename: "web/app.js" });

const payload = '<img src=x onerror="alert(1)">';
assert.equal(contexto.fechaTxt(payload), "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
assert.equal(contexto.fechaTxt("2026-11-12"), "12-11-2026");
assert.equal(contexto.fechaTxt(""), "—");
console.log("OK: fechaTxt escapa HTML y conserva el formato de fechas válidas");
