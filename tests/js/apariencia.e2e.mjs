// Preferencias de cada dispositivo: modo claro y menú lateral contraído.
import assert from "node:assert/strict";

import { CELULAR, entrar, errores, navegador } from "./navegador.mjs";

const ESCRITORIO = { viewport: { width: 1280, height: 800 } };
const fondo = (page) => page.evaluate(() => getComputedStyle(document.body).backgroundColor);

async function tema(opciones) {
  const page = await entrar("admin", opciones);
  const boton = page.locator("#boton-tema");
  const oscuro = await fondo(page);
  assert.equal(await boton.getAttribute("aria-pressed"), "false"); // el oscuro es el predeterminado

  await boton.focus();
  await page.keyboard.press("Enter");
  assert.equal(await boton.getAttribute("aria-pressed"), "true");
  const claro = await fondo(page);
  assert.notEqual(claro, oscuro);

  // Se recuerda, y ya está puesto cuando el navegador llega al <body>: no hay destello
  await page.addInitScript(() => {
    new MutationObserver((_cambios, observador) => {
      if (!document.body) return;
      window.temaAlDibujar = document.documentElement.dataset.tema;
      observador.disconnect();
    }).observe(document, { childList: true, subtree: true });
  });
  for (const ruta of ["/", "/ventas"]) {
    await page.goto(ruta);
    assert.equal(await page.evaluate(() => window.temaAlDibujar), "claro");
    assert.equal(await fondo(page), claro);
  }
  await page.context().clearCookies(); // salir cerraría también las sesiones de las demás pruebas
  await page.goto("/login");
  assert.equal(await fondo(page), claro); // también al iniciar sesión
}

async function menu() {
  const page = await entrar("admin", ESCRITORIO);
  const boton = page.locator("#contraer-menu");
  await page.locator("#grafico .grafico-lienzo").waitFor();
  const ancho = () => page.locator("#grafico svg").last().evaluate((el) => el.getBoundingClientRect().width);
  const antes = await ancho();
  await boton.click();
  assert.equal(await boton.getAttribute("aria-expanded"), "false");
  await page.waitForFunction((a) => [...document.querySelectorAll("#grafico svg")].at(-1).getBoundingClientRect().width > a + 50, antes); // el contenido usa el lugar

  // Cada icono conserva su nombre y lo muestra con el mouse o el teclado
  const globo = page.locator(".globo");
  await page.getByRole("link", { name: "Productos", exact: true }).hover();
  assert.equal(await globo.innerText(), "Productos");
  await page.keyboard.press("Escape");
  assert(await globo.isHidden());
  await page.getByRole("link", { name: "Clientes", exact: true }).focus();
  assert.equal(await globo.innerText(), "Clientes");

  await page.goto("/ventas");
  assert.equal(await page.locator("#lateral").evaluate((el) => el.offsetWidth), 76); // recordado
  await page.setViewportSize({ width: 800, height: 900 }); // en tableta el menú se abre completo
  await page.click("#abrir-menu");
  assert(await page.locator("#lateral .marca-nombre").isVisible());
  await page.keyboard.press("Escape");
  await page.setViewportSize(ESCRITORIO.viewport);
  await boton.click();
  assert.equal(await page.locator("#lateral").evaluate((el) => el.offsetWidth), 248);
}

async function iconos() {
  const page = await entrar("admin", ESCRITORIO);
  for (const ruta of ["/", "/analisis", "/informes"]) {
    await page.goto(ruta);
    await page.locator(".kpi").first().waitFor();
    for (const kpi of await page.locator(".kpi").all()) {
      assert.equal(await kpi.locator('.kpi-etiqueta > svg[aria-hidden="true"] path[d^="M"]').count(), 1, ruta);
      assert.notEqual((await kpi.locator(".kpi-etiqueta").innerText()).trim(), "");
    }
  }
}

async function logo() {
  const page = await entrar("admin", ESCRITORIO);
  await page.goto("/configuracion");
  await page.waitForFunction(() => !document.querySelector("form[inert]"));
  const guardar = page.locator("#form-logo [type=submit]");
  assert(await guardar.isDisabled());

  // Un archivo que no es una imagen: no hay vista previa y el servidor explica por qué lo rechaza
  await page.setInputFiles("#logo-archivo", { name: "logo.png", mimeType: "image/png", buffer: Buffer.from("no es una imagen") });
  await page.locator("#logo-vista").waitFor({ state: "hidden" });
  await guardar.click();
  await page.locator('#form-logo [data-error="imagen"]').waitFor();

  // Vista previa antes de guardar, y después encabeza el menú
  const punto = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
  await page.setInputFiles("#logo-archivo", { name: "logo.png", mimeType: "image/png", buffer: punto });
  await page.waitForFunction(() => document.getElementById("logo-vista").src.startsWith("blob:") && document.getElementById("logo-vista").naturalWidth);
  await guardar.click();
  await page.waitForFunction(() => document.getElementById("logo-vista").src.includes("/archivos/negocio/"));
  assert(await guardar.isDisabled());
  await page.goto("/ventas");
  assert(await page.locator("#lateral .logo-negocio").evaluate((el) => el.complete && el.naturalWidth > 0));
  assert.match(await page.locator("#lateral .marca").innerText(), /Comercio de Prueba\s+Aemi Control de Stock/);

  await page.goto("/configuracion");
  page.on("dialog", (d) => d.accept());
  await page.click("#logo-quitar");
  await page.locator("#logo-quitar").waitFor({ state: "hidden" });
  await page.goto("/ventas");
  assert.equal(await page.locator("#lateral .marca-nombre").innerText(), "Aemi");
}

try {
  await Promise.all([tema(ESCRITORIO), tema(CELULAR), menu(), iconos()]);
  await logo(); // al final: cambia el menú de todos
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
