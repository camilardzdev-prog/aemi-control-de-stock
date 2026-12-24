// Conteo físico en el celular: por búsqueda y con lector, con una venta en el medio.
import assert from "node:assert/strict";

import { CELULAR, desborda, entrar, errores, ingresar, navegador, vencerSesion } from "./navegador.mjs";

const CODIGO = "7790000000017";
const BULTO = "7790000000024";

try {
  const admin = await entrar("admin", {});
  const buscar = (sku) => admin.evaluate(async (q) => (await (await fetch(`/api/v1/variantes?q=${q}`)).json()).data.find((v) => v.sku === q), sku);
  const api = (metodo, ruta, cuerpo) => admin.evaluate(async ([m, r, c]) => {
    const { api: llamar, nuevaClave } = await import(document.querySelector('script[src*="/js/"]').src.replace(/js\/.*/, "js/core/api.js"));
    return (await llamar(m, r, { cuerpo: c, clave: nuevaClave() })).data;
  }, [metodo, ruta, cuerpo]);
  // Productos propios: los otros guiones venden los demás mientras corre este.
  for (const [sku, codigo_barras] of [["CONTEO-1", CODIGO], ["CONTEO-2", null]]) {
    await api("POST", "/api/v1/productos", { nombre: `Producto con un nombre largo para contar ${sku}`,
      variantes: [{ sku, codigo_barras, precio_compra: "50", precio_venta: "100", stock_inicial: 50 }] });
  }
  const uno = await buscar("CONTEO-1");
  const dos = await buscar("CONTEO-2");
  await api("POST", `/api/v1/variantes/${uno.id}/presentaciones`, { nombre: "Caja", factor: 6, codigo_barras: BULTO });

  const page = await entrar("deposito", CELULAR);
  await page.goto("/conteo", { waitUntil: "networkidle" });
  assert(await page.isDisabled("#confirmar"));

  // Lecturas seguidas, sin esperar la respuesta: no se pierde ninguna.
  for (const codigo of [CODIGO, BULTO, CODIGO]) {
    await page.fill("#buscador input", codigo);
    await page.press("#buscador input", "Enter");
  }
  await page.getByText(/8 contadas/).waitFor();
  assert.equal(await page.inputValue(`#cantidad-${uno.id}`), "8");

  // Por búsqueda empieza vacío: agregarlo no es haberlo contado.
  await page.fill("#buscador input", "CONTEO-2");
  await page.press("#buscador input", "Enter");
  await page.locator("#buscador .resultado button").first().click();
  const campo = page.locator(`#cantidad-${dos.id}`);
  assert.equal(await campo.inputValue(), "");
  assert(await campo.evaluate((el) => el === document.activeElement));
  await page.fill("#c-motivo", "Inventario de prueba");
  await page.click("#confirmar");
  assert.match(await page.locator(`#cantidad-${dos.id}-error`).innerText(), /Escribí la cantidad/);
  await campo.fill("0"); // cero es un conteo válido
  assert.match(await page.innerText("#resumen"), /Contados: 2 de 2 · con diferencia: 2/);
  await campo.fill(String(dos.stock_actual));
  assert.match(await page.innerText("#items"), /Coincide/);

  // Se mueve stock durante el conteo: no se ajusta nada y se vuelve a contar solo ese.
  await api("POST", "/api/v1/movimientos", { tipo: "perdida", motivo: "Rotura", items: [{ variante_id: dos.id, cantidad: 1 }] });
  page.on("dialog", (d) => d.accept());
  await page.click("#confirmar");
  await page.locator("#error-conteo:visible").waitFor();
  assert.match(await page.innerText("#error-conteo"), /no se ajustó ningún producto/);
  assert.match(await page.innerText("#items"), new RegExp(`pasó de ${dos.stock_actual} a ${dos.stock_actual - 1}`));
  assert(!(await desborda(page)), "el aviso ensancha la tabla a 390 px");
  assert.equal(await page.inputValue(`#cantidad-${dos.id}`), "");
  assert.equal(await page.inputValue(`#cantidad-${uno.id}`), "8");
  assert.equal((await buscar("CONTEO-1")).stock_actual, uno.stock_actual);

  // Vence la sesión a mitad de camino: el conteo sigue ahí.
  await page.fill(`#cantidad-${dos.id}`, String(dos.stock_actual - 1));
  await vencerSesion(page);
  await page.click("#confirmar");
  await page.waitForURL(/\/login/);
  await ingresar(page, "deposito");
  await page.getByText(/Recuperamos lo que estabas cargando/).waitFor();
  assert.equal(await page.inputValue(`#cantidad-${uno.id}`), "8");

  await page.click("#confirmar:enabled");
  await page.getByText("Conteo registrado").waitFor();
  assert.match(await page.innerText("#resultado"), /Se contaron 2 productos/);
  assert.equal((await buscar("CONTEO-1")).stock_actual, 8);
  assert.equal((await buscar("CONTEO-2")).stock_actual, dos.stock_actual - 1);
  await page.getByRole("link", { name: "Ver en Movimientos" }).click();
  await page.getByText("Conteo físico: Inventario de prueba").first().waitFor();

  const empleado = await entrar("empleado", {});
  assert.equal((await empleado.goto("/conteo")).status(), 403);
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
