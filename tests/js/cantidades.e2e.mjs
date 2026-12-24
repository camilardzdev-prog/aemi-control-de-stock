// Una cantidad imposible se marca y se conserva: nunca se registra otra distinta de la escrita.
import assert from "node:assert/strict";

import { CELULAR, desborda, entrar, errores, navegador } from "./navegador.mjs";

async function agregar(page, sku) {
  await page.fill("#buscador input", sku);
  await page.press("#buscador input", "Enter");
  await page.locator("#buscador .resultado button").first().click();
}

const CASOS = [["0", /1 o más/], ["-2", /negativa/], ["2,5", /sin decimales/], ["", /Escribí la cantidad/], ["1.500", /Escribí 1500/]];

/** El botón no registra nada: lleva al campo, que sigue mostrando lo que se escribió. */
async function rechaza(page, boton, items) {
  let envios = 0;
  page.on("request", (r) => { if (r.method() === "POST" && /\/(ventas|pedidos|compras|movimientos)$/.test(r.url())) envios += 1; });
  const campo = page.locator(`${items} .cantidad`);
  for (const [escrito, motivo] of CASOS) {
    await campo.fill(escrito);
    await campo.blur();
    assert.match(await page.locator(`${items} .campo-error:visible`).first().innerText(), motivo);
    assert.equal(await campo.getAttribute("aria-invalid"), "");
    assert(!(await desborda(page)), `${boton}: el motivo ensancha la tabla`);
    await page.click(`${boton}:enabled`);
    assert.equal(await campo.inputValue(), escrito);
    assert(await campo.evaluate((el) => el === document.activeElement), `${boton}: no lleva a la cantidad`);
  }
  assert.equal(envios, 0);
}

async function pantallas() {
  const page = await entrar("admin", CELULAR);
  page.on("dialog", (d) => d.accept());
  for (const [ruta, boton, items] of [["/ventas", "#confirmar", "#carrito"], ["/pedidos", "#guardar-pedido", "#items"],
    ["/compras", "#registrar", "#items"], ["/movimientos", "#registrar", "#items"]]) {
    await page.goto(ruta, { waitUntil: "networkidle" });
    await agregar(page, "VARIOS-7");
    await rechaza(page, boton, items);
    if (ruta !== "/movimientos") assert.equal((await page.locator("#total, #subtotal").first().innerText()).trim(), "—");
    // Volver a escanear no le suma a una cantidad que no se entiende.
    await agregar(page, "VARIOS-7");
    assert.equal(await page.inputValue(`${items} .cantidad`), "1.500");
    await page.fill(`${items} .cantidad`, "3");
    assert.equal(await page.locator(`${items} .campo-error:visible`).count(), 0);
    await page.waitForSelector(`${boton}:enabled`);
    const ancho = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert(ancho <= 0, `${ruta}: desborda ${ancho} px`);
  }
}

async function precioCero() {
  const page = await entrar("admin", {});
  const preguntas = [];
  let respuesta = false;
  page.on("dialog", (d) => { preguntas.push(d.message()); return respuesta ? d.accept() : d.dismiss(); });
  await page.goto("/productos", { waitUntil: "networkidle" });
  await page.click("#nuevo-producto");
  await page.fill("#p-nombre", "Bolsa de regalo");
  for (const [campo, valor] of Object.entries({ sku: "GRATIS-1", precio_compra: "5", precio_venta: "0", stock_inicial: "10" })) {
    await page.fill(`#variantes [name=${campo}]`, valor);
  }
  await page.click("#form-producto [type=submit]");
  assert.equal(preguntas.length, 1);
  assert.match(preguntas[0], /Precio de venta \$ 0 en GRATIS-1: se va a entregar sin cobrar/);
  assert(await page.isVisible("#form-producto")); // al decir que no, queda todo escrito
  assert.equal(await page.inputValue("#p-nombre"), "Bolsa de regalo");
  respuesta = true;
  await page.click("#form-producto [type=submit]");
  await page.getByText("Producto creado.").waitFor();

  // Se vende, con el aviso a la vista.
  await page.goto("/ventas", { waitUntil: "networkidle" });
  await agregar(page, "GRATIS-1");
  assert.match(await page.innerText("#carrito .precio-linea"), /Precio \$ 0: se entrega sin cargo/);
  await page.click("#confirmar:enabled");
  await page.getByText(/^Venta V-\d+ registrada/).waitFor();
}

try {
  const fallas = (await Promise.allSettled([pantallas(), precioCero()])).filter((r) => r.status === "rejected");
  assert.equal(fallas.length, 0, [...fallas.map((f) => f.reason.stack), ...errores].join("\n\n"));
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
