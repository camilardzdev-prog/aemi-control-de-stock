// Cobrar desde el celular: el total y el botón quedan fijos mientras hay productos cargados.
import assert from "node:assert/strict";

import { CELULAR, entrar, errores, navegador } from "./navegador.mjs";

async function agregar(page, desde, hasta) {
  for (let n = desde; n <= hasta; n += 1) {
    await page.fill("#buscador input", `VARIOS-${n}`);
    await page.press("#buscador input", "Enter");
    await page.locator("#buscador .resultado button").first().click();
  }
}

/** true si el centro del elemento se ve y se puede tocar. */
const alcanzable = (page, selector) => page.locator(selector).first().evaluate((el) => {
  const r = el.getBoundingClientRect();
  return Boolean(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)?.closest("button, input, select, p") === el);
});

const enFoco = (page, selector) => page.locator(selector).first().evaluate((el) => el === document.activeElement);

async function barraFija(page, boton, total, donde) {
  for (const parte of [0, 0.5, 1]) {
    await page.evaluate((p) => window.scrollTo(0, document.body.scrollHeight * p), parte);
    for (const selector of [boton, total]) assert(await alcanzable(page, selector), `${donde}: ${selector} no se alcanza (desplazado ${parte})`);
  }
  const { hueco, desborde, final } = await page.evaluate(() => {
    const cobro = document.querySelector(".cobro").getBoundingClientRect();
    return {
      hueco: document.getElementById("barra-celular").getBoundingClientRect().top - cobro.bottom,
      desborde: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      final: cobro.top - document.getElementById("contenido").lastElementChild.getBoundingClientRect().bottom,
    };
  });
  assert(Math.abs(hueco) <= 1, `${donde}: no apoya en la barra de navegación`);
  assert.equal(desborde, 0, donde);
  assert(final >= 0, `${donde}: tapa el final de la página`);
}

async function ventas(width) {
  const page = await entrar("admin", { ...CELULAR, viewport: { width, height: 740 } });
  await page.goto("/ventas");
  assert.equal(await page.locator(".cobro").evaluate((el) => getComputedStyle(el).position), "static"); // sin carga no ocupa lugar
  let cargados = 0;
  for (const cantidad of [1, 2, 10]) {
    await agregar(page, cargados + 1, cantidad);
    cargados = cantidad;
    await page.waitForFunction((t) => document.getElementById("resumen-carga").textContent === t, ` · ${cantidad} producto${cantidad > 1 ? "s" : ""}`);
    assert.match(await page.locator("#total").innerText(), new RegExp(`^\\$\\s${cantidad === 10 ? "1.000" : cantidad * 100},00$`));
    await barraFija(page, "#confirmar", "#total", `ventas ${width}px, ${cantidad}`);
  }

  // Ningún campo queda debajo de la barra al recibir el foco
  for (const campo of ["#v-metodo", "#v-descuento", "#v-cliente", "#cliente-venta input"]) {
    await page.focus(campo);
    assert(await alcanzable(page, campo), `${campo} quedó tapado a ${width}px`);
  }

  // Si falta un dato, el botón lleva hasta él y no envía nada
  let envios = 0;
  page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/api/v1/ventas")) envios += 1; });
  await page.selectOption("#v-metodo", "cuenta_corriente");
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.click("#confirmar");
  assert(await enFoco(page, "#cliente-venta input"));
  assert(await alcanzable(page, "#cliente-venta input"));
  await page.selectOption("#v-metodo", "efectivo");
  await page.fill("#v-descuento", "abc");
  await page.click("#confirmar");
  assert(await enFoco(page, "#v-descuento"));
  await page.fill("#v-descuento", "");
  assert.equal(envios, 0);

  // Un rechazo del servidor queda a la vista, por encima de la barra
  await page.route("**/api/v1/ventas", (r) => (r.request().method() === "POST"
    ? r.fulfill({ status: 409, json: { error: { code: "conflicto", message: "Rechazo de prueba." } } }) : r.fallback()));
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.click("#confirmar");
  await page.locator("#error-venta").waitFor();
  await page.waitForFunction(() => !document.getElementById("confirmar").disabled);
  assert(await alcanzable(page, "#error-venta"));
  await page.unroute("**/api/v1/ventas");

  // Con el teclado abierto vuelve a su lugar en el formulario
  await page.evaluate(() => document.getElementById("panel").classList.add("teclado-abierto"));
  assert.equal(await page.locator(".cobro").evaluate((el) => getComputedStyle(el).position), "static");
  await page.evaluate(() => document.getElementById("panel").classList.remove("teclado-abierto"));

  // Dos toques seguidos registran una sola venta, y la barra se va con el carrito
  envios = 0;
  await page.locator("#confirmar").evaluate((b) => { b.click(); b.click(); });
  await page.waitForSelector("#carrito .vacio");
  assert.equal(envios, 1);
  assert.equal(await page.locator(".cobro").evaluate((el) => getComputedStyle(el).position), "static");
}

async function fotos() {
  const page = await entrar("admin", { viewport: { width: 1280, height: 800 } });
  for (const ruta of ["/ventas", "/pedidos", "/compras"]) {
    await page.goto(ruta);
    await agregar(page, 1, 2);
    const filas = page.locator(".tabla-viva tbody tr");
    await page.waitForFunction(() => document.querySelector(".tabla-viva .miniatura img")?.naturalWidth > 0);
    assert.equal(await filas.nth(1).locator(".miniatura svg").count(), 1, `${ruta}: sin foto va el dibujo`);
    const medidas = await page.locator(".miniatura").evaluateAll((els) => els.map((e) => `${e.offsetWidth}x${e.offsetHeight}`));
    assert.deepEqual(medidas, ["44x44", "44x44"]);
  }
  // Si la foto no carga también va el dibujo
  await page.route("**/api/v1/archivos/**", (r) => r.abort());
  await page.goto("/ventas");
  await page.getByRole("button", { name: "Descartar" }).click(); // la venta que quedó sin confirmar
  await agregar(page, 1, 1);
  await page.locator(".tabla-viva .miniatura svg").waitFor();
  assert.equal(await page.locator(".tabla-viva .miniatura img").count(), 0);
}

async function pedidosYCompras() {
  const page = await entrar("admin", { ...CELULAR, viewport: { width: 360, height: 740 } });
  await page.goto("/pedidos");
  await agregar(page, 1, 2);
  await page.waitForSelector("#guardar-pedido:enabled");
  await barraFija(page, "#guardar-pedido", "#subtotal", "pedidos");
  // Sin conexión no hay cotización: el botón lleva a reintentarla
  await page.route("**/api/v1/ventas/cotizar", (r) => r.abort());
  await page.locator("#items .cantidad").first().fill("3");
  await page.locator("#error-cotizacion button").waitFor();
  await page.click("#guardar-pedido");
  assert(await enFoco(page, "#error-cotizacion button"));

  await page.goto("/compras");
  await agregar(page, 1, 2);
  await barraFija(page, "#registrar", "#total", "compras");
  await page.locator("#items input.importe").nth(1).fill("");
  await page.click("#registrar");
  assert(await enFoco(page, "#items tr:nth-child(2) input.importe"));
  await page.locator("#items input.importe").nth(1).fill("60");
  await page.click("#registrar"); // sin proveedor: lo rechaza el servidor
  await page.locator('[data-error="proveedor_id"]').waitFor();
  await page.waitForFunction(() => document.activeElement?.id === "c-proveedor");
  assert(await alcanzable(page, "#c-proveedor"));
}

try {
  await Promise.all([ventas(360), ventas(390), pedidosYCompras(), fotos()]);
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
