// La sesión vence con algo a medio cargar: se ingresa de nuevo y se continúa donde estaba.
import assert from "node:assert/strict";

import { CELULAR, entrar, errores, ingresar, navegador } from "./navegador.mjs";

const COMPLETA = { waitUntil: "networkidle" };
const guardados = (page) => page.evaluate(() => Object.keys(sessionStorage).filter((k) => k.includes("borrador")));

async function agregar(page, sku) {
  await page.fill("#buscador input", sku);
  await page.press("#buscador input", "Enter");
  await page.locator("#buscador .resultado button").first().click();
}

/** Sin la cookie, el servidor responde lo mismo que con la sesión vencida. */
async function vencer(page, accion) {
  const avisos = [];
  const anotar = (d) => { avisos.push(d.type()); d.accept(); };
  page.on("dialog", anotar);
  await page.waitForLoadState("networkidle"); // una respuesta en camino volvería a dejar la cookie
  await page.context().clearCookies();
  await accion();
  await page.waitForURL(/\/login\?siguiente=/);
  page.off("dialog", anotar);
  assert.deepEqual(avisos, [], "pide confirmar la salida aunque la carga se conserva");
  await page.waitForSelector("#login-borrador:visible");
}

const contar = (page, ruta) => page.evaluate(async (r) => (await (await fetch(r)).json()).meta.total, ruta);

async function ventaCompleta() {
  const page = await entrar("empleado", CELULAR);
  await page.goto("/ventas");
  await agregar(page, "VARIOS-2");
  await page.fill("#carrito .cantidad", "3");
  await page.fill("#v-cliente", "Mostrador");
  await page.selectOption("#v-metodo", "debito");
  await page.waitForSelector("#confirmar:enabled");
  await vencer(page, () => page.click("#confirmar"));
  const [clave] = await guardados(page);
  const guardado = await page.evaluate((k) => sessionStorage.getItem(k), clave);
  assert.doesNotMatch(guardado, /precio|stock|Producto de prueba/); // solo lo escrito y los identificadores

  await ingresar(page, "empleado");
  assert.equal(new URL(page.url()).pathname, "/ventas");
  await page.waitForSelector("#confirmar:enabled");
  assert.equal(await page.inputValue("#carrito .cantidad"), "3");
  assert.equal(await page.inputValue("#v-cliente"), "Mostrador");
  assert.equal(await page.inputValue("#v-metodo"), "debito");
  assert.match(await page.innerText("#total"), /300,00/);
  assert.match(await page.innerText(".alerta-aviso"), /Recuperamos lo que estabas cargando\. Los precios y el stock son los de ahora/);
  await page.click("#confirmar");
  await page.getByText(/^Venta V-\d+ registrada/).waitFor();
  assert.deepEqual(await guardados(page), []);
}

async function ventaQuePudoLlegar() {
  const page = await entrar("admin", {});
  await page.goto("/ventas");
  await agregar(page, "VARIOS-3");
  await page.waitForSelector("#confirmar:enabled");
  await page.route("**/api/v1/ventas", async (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    await r.fetch(); // el servidor la registra y la respuesta se pierde
    return r.abort("connectionreset");
  });
  await page.click("#confirmar");
  await page.waitForSelector("#error-venta:visible");
  await page.unroute("**/api/v1/ventas");
  await vencer(page, () => page.click("#confirmar"));
  await ingresar(page, "admin");
  await page.waitForSelector("#confirmar:enabled");
  assert.match(await page.innerText(".alerta-aviso"), /No sabemos si llegó a registrarse/);
  await page.click("#confirmar");
  await page.getByText(/ya había quedado registrada en el intento anterior: no se repitió/).waitFor();
  assert.equal(await contar(page, "/api/v1/movimientos?tipo=salida_venta&q=VARIOS-3"), 1);
}

async function otraPersona() {
  const page = await entrar("caja", {});
  await page.goto("/ventas");
  await agregar(page, "VARIOS-4");
  await page.locator("#carrito .cantidad").waitFor();
  await vencer(page, () => page.fill("#carrito .cantidad", "2"));
  await ingresar(page, "admin");
  await page.goto("/ventas", COMPLETA);
  assert.equal(await page.locator("#carrito .cantidad").count(), 0);
  assert.deepEqual(await guardados(page), []);

  // Cerrar sesión a propósito también lo borra, aunque después ingrese la misma persona.
  await agregar(page, "VARIOS-4");
  await page.locator("#carrito .cantidad").waitFor();
  await page.click("#boton-salir");
  await page.waitForURL(/\/login$/);
  assert.deepEqual(await guardados(page), []);
}

async function compraYPedido() {
  const page = await entrar("admin", {});
  await page.goto("/compras", COMPLETA);
  await page.selectOption("#c-proveedor", { label: "Proveedor de prueba" });
  await page.fill("#c-comprobante", "A-77");
  await agregar(page, "VARIOS-5");
  await page.fill("#items .cantidad", "4");
  await page.fill("#items .importe", "61,50");
  await vencer(page, () => page.click("#registrar"));
  await ingresar(page, "admin");
  await page.locator("#items .importe").waitFor();
  assert.equal(await page.inputValue("#items .importe"), "61,50");
  assert.equal(await page.inputValue("#items .cantidad"), "4");
  assert.equal(await page.inputValue("#c-comprobante"), "A-77");
  assert.match(await page.innerText("#total"), /246,00/);
  await page.click("#registrar");
  await page.getByText(/^Compra C-\d+ registrada/).waitFor();

  await page.goto("/pedidos", COMPLETA);
  await agregar(page, "VARIOS-6");
  await page.fill("#p-notas", "Retira a la tarde");
  await page.check("[name=reservar]");
  await page.waitForSelector("#guardar-pedido:enabled");
  await vencer(page, () => page.click("#guardar-pedido"));
  await ingresar(page, "admin");
  await page.waitForSelector("#guardar-pedido:enabled");
  assert.equal(await page.inputValue("#p-notas"), "Retira a la tarde");
  assert(await page.isChecked("[name=reservar]"));
  // Descartar es cancelar: no queda nada en pantalla ni guardado.
  await page.getByRole("button", { name: "Descartar" }).click();
  assert.equal(await page.locator("#items .cantidad").count(), 0);
  await page.goto("/pedidos", COMPLETA);
  assert.deepEqual(await guardados(page), []);
}

try {
  // otraPersona cierra la sesión del administrador en todos lados: va después de los demás.
  const juntos = Promise.allSettled([ventaCompleta, ventaQuePudoLlegar, compraYPedido].map((f) => f()));
  const fallas = [...await juntos, ...await Promise.allSettled([otraPersona()])].filter((r) => r.status === "rejected");
  assert.equal(fallas.length, 0, [...fallas.map((f) => f.reason.stack), ...errores].join("\n\n"));
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
