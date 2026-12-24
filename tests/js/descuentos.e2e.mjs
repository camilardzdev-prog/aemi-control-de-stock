// Descuentos: qué ve quien vende y qué ve el administrador, sin máximo definido y con él.
import assert from "node:assert/strict";

import { CELULAR, entrar, errores, navegador } from "./navegador.mjs";

async function vender(page, descuento) {
  await page.fill("#buscador input", "VARIOS-8");
  await page.press("#buscador input", "Enter");
  await page.locator("#buscador .resultado button").first().click();
  await page.fill("#v-descuento", descuento);
  await page.click("#confirmar:enabled");
}

async function definir(page, valor, estado) {
  await page.fill("#po-descuento", valor);
  await page.click("#form-politicas [type=submit]");
  await page.waitForFunction((t) => document.getElementById("po-estado").textContent.includes(t), estado);
}

try {
  const admin = await entrar("admin", {});
  await admin.goto("/configuracion", { waitUntil: "networkidle" });
  assert.match(await admin.innerText("#po-estado"), /solo el administrador puede aplicar descuentos/i);

  const page = await entrar("empleado", CELULAR);
  await page.goto("/ventas", { waitUntil: "networkidle" });
  assert.match(await page.innerText("#v-descuento-ayuda"), /administrador tiene que definir el máximo/);
  await vender(page, "5");
  await page.locator('[data-error="descuento"]:visible').waitFor();
  assert.match(await page.innerText('[data-error="descuento"]'), /administrador tiene que definir el descuento máximo en Configuración/);
  assert.equal(await page.inputValue("#v-descuento"), "5"); // se conserva para corregirlo

  await definir(admin, "10", "hasta 10 %");
  await page.click("#confirmar"); // sin recargar: decide el servidor
  await page.getByText(/^Venta V-\d+ registrada: \$\s95,00/).waitFor();
  await page.goto("/ventas", { waitUntil: "networkidle" });
  assert.match(await page.innerText("#v-descuento-ayuda"), /Hasta 10 %/);

  await admin.goto("/ventas", { waitUntil: "networkidle" });
  assert.equal(await admin.locator("#v-descuento-ayuda").count(), 0);
  await admin.goto("/configuracion", { waitUntil: "networkidle" });
  await definir(admin, "0", "Solo el administrador puede aplicar descuentos");
  await definir(admin, "", "no hay un máximo definido");
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
