// Tests de la espera al tipear, la cancelación de consultas y la caché de categorías (node --test).
import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";

import { api, esCancelado } from "../../app/static/js/core/api.js";
import { categorias, enCache, olvidarCache } from "../../app/static/js/core/cache.js";
import { esperar } from "../../app/static/js/core/ui.js";

// sessionStorage mínimo: las claves guardadas quedan como propiedades enumerables.
function almacenamiento() {
  const datos = {};
  Object.defineProperties(datos, {
    getItem: { value: (k) => (k in datos ? datos[k] : null) },
    setItem: { value: (k, v) => { datos[k] = String(v); } },
    removeItem: { value: (k) => { delete datos[k]; } },
  });
  return datos;
}

function respuesta(cuerpo, status = 200) {
  return { ok: status < 400, status, json: async () => cuerpo };
}

beforeEach(() => {
  globalThis.sessionStorage = almacenamiento();
});

test("esperar ejecuta una sola vez, después de la última tecla", () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const llamadas = [];
    const fn = esperar((x) => llamadas.push(x), 300);
    fn("r"); mock.timers.tick(100);
    fn("re"); mock.timers.tick(100);
    fn("rem"); mock.timers.tick(299);
    assert.deepEqual(llamadas, []);
    mock.timers.tick(1);
    assert.deepEqual(llamadas, ["rem"]);
    fn("x"); fn.cancelar(); mock.timers.tick(1000);
    assert.deepEqual(llamadas, ["rem"]);
    assert.equal(fn.ahora("ya"), 2); // Enter: sin esperar
    assert.deepEqual(llamadas, ["rem", "ya"]);
  } finally {
    mock.timers.reset();
  }
});

test("una consulta cancelada se informa como 'cancelado', no como error de conexión", async () => {
  globalThis.fetch = (_url, { signal }) => new Promise((_ok, falla) => {
    signal.addEventListener("abort", () => falla(Object.assign(new Error("abortado"), { name: "AbortError" })));
  });
  const controlador = new AbortController();
  const pedido = api("GET", "/api/v1/productos?q=rem", { signal: controlador.signal });
  controlador.abort();
  await assert.rejects(pedido, (e) => esCancelado(e) && e.status === 0);

  globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
  await assert.rejects(api("GET", "/api/v1/productos"), (e) => !esCancelado(e) && e.code === "sin_conexion");
});

test("las categorías se piden una vez y se reutilizan hasta que vencen", async () => {
  const pedidos = [];
  globalThis.fetch = async (url) => {
    pedidos.push(url);
    return respuesta({ data: [{ id: 1, nombre: "Remeras", descripcion: "x", productos_activos: 3 }], meta: {} });
  };
  const [a, b] = await Promise.all([categorias(), categorias()]); // al mismo tiempo: un solo pedido
  assert.deepEqual(a, [{ id: 1, nombre: "Remeras" }]); // solo id y nombre
  assert.deepEqual(b, a);
  assert.equal(pedidos.length, 1);
  assert.match(pedidos[0], /activo=1/);
  await categorias();
  assert.equal(pedidos.length, 1); // desde sessionStorage

  const t0 = Date.now();
  await enCache("prueba", async () => ["v1"], { ahora: t0 });
  assert.deepEqual(await enCache("prueba", async () => ["v2"], { ahora: t0 + 60_000 }), ["v1"]);
  assert.deepEqual(await enCache("prueba", async () => ["v3"], { ahora: t0 + 5 * 60_000 + 1 }), ["v3"]); // vencida

  olvidarCache(); // al cerrar o iniciar sesión
  await categorias();
  assert.equal(pedidos.length, 2);
  assert.equal(Object.keys(sessionStorage).filter((k) => k.startsWith("aemicode.cache.")).length, 1);
});

test("sin sessionStorage (bloqueado) la caché sigue funcionando sin romper la página", async () => {
  globalThis.sessionStorage = {
    getItem() { throw new Error("bloqueado"); },
    setItem() { throw new Error("bloqueado"); },
    removeItem() { throw new Error("bloqueado"); },
  };
  assert.deepEqual(await enCache("bloqueada", async () => [1]), [1]);
  assert.doesNotThrow(() => olvidarCache());
});

test("un error al obtener no queda guardado y permite reintentar", async () => {
  let intentos = 0;
  const obtener = async () => { intentos += 1; if (intentos === 1) throw new Error("falló"); return ["ok"]; };
  await assert.rejects(enCache("reintento", obtener));
  assert.deepEqual(await enCache("reintento", obtener), ["ok"]);
});
