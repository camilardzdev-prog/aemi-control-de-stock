// Cuando algo sale mal: el error aparece junto al dato que lo causó y no se pierde lo cargado.
import assert from "node:assert/strict";

import { CELULAR, entrar, errores, navegador } from "./navegador.mjs";

async function varianteQuitada() {
  const page = await entrar("admin", {});
  await page.goto("/productos");
  await page.click("#nuevo-producto");
  await page.fill("#p-nombre", "Remera con variante quitada");
  await page.check("#p-variantes");
  await page.click("#agregar-variante");
  await page.click("#agregar-variante");
  const filas = page.locator("#variantes fieldset");
  const completar = async (n, sku, talle) => {
    for (const [campo, valor] of Object.entries({ sku, atributos: `talle=${talle}`, precio_compra: "10", precio_venta: "20" })) {
      await filas.nth(n).locator(`[name=${campo}]`).fill(valor);
    }
  };
  await completar(0, "RQ-1", "S");
  await filas.nth(1).getByRole("button", { name: "Quitar variante" }).click();
  await completar(1, "RQ-2", "M");
  await page.click("#agregar-variante");
  await completar(2, "", "L");
  const repetidos = await page.$$eval("#variantes input", (campos) => campos.length - new Set(campos.map((c) => c.id)).size);
  assert.equal(repetidos, 0, "hay id repetidos: la etiqueta lleva a otra variante");
  await page.click("#form-producto [type=submit]");
  await filas.nth(2).locator(".campo-error:not([hidden])").waitFor();
  assert.equal(await filas.nth(1).locator(".campo-error:not([hidden])").count(), 0);
  assert.deepEqual(await filas.locator("legend").allInnerTexts(), ["Variante 1", "Variante 2", "Variante 3"]);
}

async function descuentoMayorAlTotal() {
  const page = await entrar("admin", CELULAR);
  await page.goto("/ventas");
  assert.doesNotMatch(await page.innerText("#carrito"), /izquierda/); // en el celular está arriba
  await page.fill("#buscador input", "VARIOS-1");
  await page.press("#buscador input", "Enter");
  await page.locator("#buscador .resultado button").first().click();
  await page.fill("#v-descuento", "100,01"); // el producto vale 100
  await page.waitForSelector("#confirmar:enabled");
  await page.click("#confirmar");
  assert.equal(await page.innerText('[data-error="descuento"]'), "No puede superar el subtotal.");
  assert.equal(await page.evaluate(() => document.activeElement.id), "v-descuento");

  // Recargar con productos cargados pide confirmación; con el carrito vacío, no.
  const avisos = [];
  page.on("dialog", (d) => { avisos.push(d.type()); d.dismiss(); });
  await page.evaluate(() => setTimeout(() => location.reload(), 0));
  await page.waitForTimeout(500);
  assert.deepEqual(avisos, ["beforeunload"]);
  assert.equal(await page.locator("#carrito .cantidad").count(), 1);
  await page.locator("#carrito .boton-icono").click();
  await page.goto("/pedidos");
  assert.equal(avisos.length, 1);
}

async function revisionDeOtraPlanilla() {
  const page = await entrar("admin", {});
  await page.goto("/importacion");
  const revisar = async (name, texto) => {
    await page.setInputFiles("#i-archivo", { name, mimeType: "text/csv", buffer: Buffer.from(texto) });
    await page.click("#form-importar [type=submit]");
  };
  const confirmar = page.getByRole("button", { name: "Confirmar importación" });
  await revisar("buena.csv", "nombre,sku,precio_compra,precio_venta\nPlanilla,PLA-1,1,2\n");
  await confirmar.waitFor();
  await revisar("mala.csv", "nombre,sku,precio_compra,precio_venta,peso\nPlanilla,PLA-1,1,2,3\n");
  await page.locator("#error-importar:not([hidden])").waitFor();
  assert.match(await page.innerText("#error-importar"), /No se reconocen: peso/);
  assert.equal(await confirmar.count(), 0, "se ofrece confirmar la planilla anterior");
}

async function medioDePago() {
  const page = await entrar("admin", {});
  await page.goto("/ventas");
  assert.equal(await page.locator('#lista td[data-titulo="Pago"]').first().innerText(), "Efectivo");
}

async function paginaDeError() {
  const page = await entrar("empleado", {});
  assert.equal((await page.goto("/informes")).status(), 403);
  assert.match(await page.innerText("main"), /No tenés permiso/);
  await page.getByRole("link", { name: "Volver al inicio" }).click();
  assert.equal(new URL(page.url()).pathname, "/");
}

try {
  const recorridos = [varianteQuitada, descuentoMayorAlTotal, revisionDeOtraPlanilla, medioDePago, paginaDeError];
  const fallas = (await Promise.allSettled(recorridos.map((f) => f()))).filter((r) => r.status === "rejected");
  assert.equal(fallas.length, 0, fallas.map((f) => f.reason.message).join("\n\n"));
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
