// Cortes de conexión: un solo "Reintentar" recupera todo lo que falló en la pantalla.
import assert from "node:assert/strict";

import { entrar, errores, navegador } from "./navegador.mjs";

const API = "**/api/v1/**";
const ESCRITORIO = { viewport: { width: 1440, height: 900 } };
const conError = (page) => page.locator("main .estado-error:visible");
const reintentar = (page) => page.locator("main .estado-error:visible button").first();

async function sinErrores(page) {
  await page.waitForLoadState("networkidle");
  await page.waitForFunction(() => !document.querySelector("main .estado-error, main .estado-cargando, main form[inert]"));
}

/** Cuenta las consultas a la API que hace la página mientras corre fn. */
async function consultas(page, fn) {
  const pedidas = [];
  const anotar = (r) => { if (r.url().includes("/api/v1/")) pedidas.push(new URL(r.url()).pathname); };
  page.on("request", anotar);
  await fn();
  page.off("request", anotar);
  return pedidas;
}

async function inicio() {
  const page = await entrar("admin", ESCRITORIO);
  await page.route(API, (r) => r.abort());
  await page.goto("/");
  await page.waitForFunction(() => document.querySelectorAll("main .estado-error").length === 5);
  assert.equal(await page.locator("main [role=alert]").count(), 1); // el corte se anuncia una sola vez

  // Si vuelve a fallar, sigue pudiéndose reintentar
  await reintentar(page).click();
  await page.waitForFunction(() => document.querySelectorAll("main .estado-error").length === 5);

  // Vuelve la conexión: un clic (o dos seguidos) recupera los cinco bloques con una consulta
  await page.unroute(API);
  const pedidas = await consultas(page, async () => {
    await reintentar(page).evaluate((b) => { b.click(); b.click(); });
    await sinErrores(page);
  });
  assert.deepEqual(pedidas, ["/api/v1/dashboard"]);
  assert.equal(await page.locator("#kpis .kpi").count(), 6);
  for (const id of ["grafico", "vendidos", "alertas", "movimientos"]) assert(await page.locator(`#${id} > :not(.estado)`).count(), id);
}

async function parcial() {
  const page = await entrar("admin", ESCRITORIO);
  await page.route(/analisis\/(ventas|inventario)/, (r) => r.abort());
  await page.goto("/analisis");
  await page.waitForLoadState("networkidle");
  assert.equal(await conError(page).count(), 4); // indicadores, evolución, rentabilidad e inventario
  await page.locator("#ranking .barras-h").evaluate((el) => { el.dataset.intacto = "si"; });
  await page.unroute(/analisis\/(ventas|inventario)/);
  const pedidas = await consultas(page, async () => { await reintentar(page).click(); await sinErrores(page); });
  assert.deepEqual(pedidas.sort(), ["/api/v1/analisis/inventario", "/api/v1/analisis/ventas"]);
  assert.equal(await page.locator("#ranking [data-intacto]").count(), 1); // lo que ya estaba no se toca

  // La respuesta de un período viejo que llega tarde no pisa la del nuevo
  let soltar;
  const demora = new Promise((listo) => { soltar = listo; });
  await page.goto("/");
  await page.locator("#grafico .grafico-lienzo").waitFor();
  await page.route(/dashboard\?dias=7$/, async (r) => { await demora; await r.continue().catch(() => {}); });
  await page.selectOption("#i-periodo", "7");
  await page.selectOption("#i-periodo", "90");
  await page.waitForFunction(() => document.querySelector("#grafico .grafico-lienzo")?.getAttribute("aria-valuemax") === "90");
  soltar();
  await page.waitForLoadState("networkidle");
  assert.equal(await page.locator("#grafico .grafico-lienzo").getAttribute("aria-valuemax"), "90");
  assert.match(await page.locator("#kpis").innerText(), /90 días/);
}

/** Las demás pantallas: se corta todo, vuelve la conexión y un solo clic las deja completas. */
async function pantallas(rutas) {
  const page = await entrar("admin", ESCRITORIO);
  for (const ruta of rutas) {
    await page.route(API, (r) => r.abort());
    await page.evaluate(() => sessionStorage.clear()); // las categorías quedan en caché
    await page.goto(ruta);
    await page.waitForLoadState("networkidle");
    assert(await conError(page).count(), `${ruta}: el corte no se ve`);
    await page.unroute(API);
    await reintentar(page).click();
    await sinErrores(page).catch(() => assert.fail(`${ruta}: quedó algo sin recuperar`));
    if (ruta === "/configuracion") {
      assert.equal(await page.inputValue("#m-codigo"), "ARS");
      assert.notEqual(await page.inputValue("#r-idem"), "");
    }
    const opciones = { "/productos": "#f-categoria", "/informes": "#f-categoria", "/compras": "#c-proveedor" }[ruta];
    if (opciones) assert(await page.locator(`${opciones} option`).count() > 1, `${ruta}: faltan opciones`);
  }
}

try {
  await Promise.all([inicio(), parcial(),
    pantallas(["/configuracion", "/informes", "/analisis", "/productos", "/compras"]),
    pantallas(["/ventas", "/pedidos", "/clientes", "/listas-precios", "/movimientos", "/proveedores"])]);
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
