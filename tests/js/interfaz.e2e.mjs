// Pantallas en un navegador real: gráficos interactivos, menú del celular según el rol y ningún
// desplazamiento lateral. Lo ejecuta tests/mysql/test_interfaz_db.py con datos ficticios.
import assert from "node:assert/strict";

const { chromium } = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const { BASE, CLAVE } = process.env;
const ROLES = JSON.parse(process.env.ROLES); // {rol: email}
const navegador = await chromium.launch({ channel: process.env.NAVEGADOR || "msedge", headless: true });
const CELULAR = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
const errores = [];

async function entrar(rol, opciones) {
  const contexto = await navegador.newContext({ baseURL: BASE, locale: "es-AR", ...opciones });
  const page = await contexto.newPage();
  page.setDefaultTimeout(8000);
  page.on("pageerror", (e) => errores.push(`${rol}: ${e.message}`));
  await page.goto("/login");
  await page.fill("[name=email]", ROLES[rol]);
  await page.fill("[name=password]", CLAVE);
  await page.click("[type=submit]");
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
  await page.waitForLoadState("networkidle");
  return page;
}

async function graficos() {
  const page = await entrar("admin", { viewport: { width: 1440, height: 900 } });
  const lienzo = page.locator("#evolucion .grafico-lienzo");
  const texto = () => lienzo.getAttribute("aria-valuetext");
  await page.goto("/analisis");
  await lienzo.waitFor();

  // Mouse: valor exacto del último día. Es el mismo que muestra la tabla.
  const caja = await lienzo.boundingBox();
  await page.mouse.move(caja.x + caja.width - 14, caja.y + 100);
  const detalle = await page.locator("#evolucion .grafico-detalle").innerText();
  await page.click("#evolucion summary");
  const exacto = await page.locator("#evolucion tbody tr:last-child td:nth-child(2)").innerText();
  assert.match(exacto, /^\$\s100,00$/);
  assert(detalle.includes(exacto), detalle);
  assert.match(detalle, /Período anterior \(\d\d\/\d\d\)/); // con la fecha que se compara

  // Teclado: flechas, inicio, fin y Escape
  await lienzo.focus();
  const ultimo = await texto();
  await page.keyboard.press("ArrowLeft");
  assert.notEqual(await texto(), ultimo);
  await page.keyboard.press("Home");
  assert.equal(await lienzo.getAttribute("aria-valuenow"), "1");
  await page.keyboard.press("End");
  assert.equal(await texto(), ultimo);
  await page.keyboard.press("Escape");
  assert(await page.locator("#evolucion .grafico-detalle").isHidden());

  // Leyenda: oculta una serie, pero nunca todas
  const [actual, anterior] = [0, 1].map((n) => page.locator("#evolucion .grafico-serie").nth(n));
  await anterior.click();
  assert.equal(await anterior.getAttribute("aria-pressed"), "false");
  assert.doesNotMatch(await texto(), /anterior/);
  assert.equal(await page.locator("#evolucion .grafico-svg .grafico-linea").count(), 1);
  await actual.click();
  assert.equal(await actual.getAttribute("aria-pressed"), "true");

  // Cambio de período, error y reintento en Inicio
  await page.goto("/");
  await page.locator("#grafico .grafico-lienzo").waitFor();
  assert.equal(await page.locator("#grafico .grafico-lienzo").getAttribute("aria-valuemax"), "30");
  await page.route("**/api/v1/dashboard*", (r) => r.abort());
  await page.selectOption("#i-periodo", "7");
  await page.locator("#grafico .estado-error").waitFor();
  await page.unroute("**/api/v1/dashboard*");
  await page.click("#grafico >> text=Reintentar");
  await page.waitForFunction(() => document.querySelector("#grafico .grafico-lienzo")?.getAttribute("aria-valuemax") === "7");

  // La grilla de indicadores no deja huecos: cada renglón llega hasta el borde derecho.
  for (const ancho of [1024, 1280, 1440, 1920]) {
    await page.setViewportSize({ width: ancho, height: 900 });
    for (const ruta of ["/", "/analisis", "/informes"]) {
      await page.goto(ruta);
      await page.locator(".kpi-secundarios").waitFor();
      const bordes = await page.locator(".kpi-secundarios > *").evaluateAll((tarjetas) => {
        const renglones = new Map();
        for (const t of tarjetas) { const r = t.getBoundingClientRect(); renglones.set(Math.round(r.top), Math.round(r.right)); }
        return [...renglones.values()];
      });
      assert.equal(new Set(bordes).size, 1, `${ruta} a ${ancho}: ${bordes}`);
    }
  }

  // Ventas: con muchos productos el total y el botón siguen a la vista
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/ventas");
  for (let n = 1; n <= 8; n += 1) {
    await page.fill("#buscador input", `VARIOS-${n}`);
    await page.press("#buscador input", "Enter");
    await page.click("#buscador button");
    assert(await page.locator("#buscador input").evaluate((el) => el === document.activeElement)); // lista para escanear
  }
  await page.waitForSelector("#confirmar:enabled");
  for (const sel of ["#total", "#confirmar"]) {
    const visible = await page.locator(sel).evaluate((el) => {
      const r = el.getBoundingClientRect();
      return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)?.closest(`#${el.id}`) === el;
    });
    assert(visible, `${sel} quedó tapado`);
  }
}

const DESTINOS = {
  admin: ["Inicio", "Ventas", "Productos", "Pedidos"],
  empleado: ["Inicio", "Ventas", "Productos", "Pedidos"],
  caja: ["Inicio", "Ventas", "Productos", "Clientes"],
  deposito: ["Inicio", "Productos", "Pedidos", "Compras"],
  auditor: ["Inicio", "Ventas", "Productos", "Pedidos"],
};

async function celular(rol) {
  const page = await entrar(rol, CELULAR);
  const barra = page.locator("#barra-celular");
  assert.deepEqual(await barra.locator("a span").allInnerTexts(), DESTINOS[rol]);
  assert.equal((await barra.locator("[aria-current=page]").innerText()).trim(), "Inicio");
  for (const caja of await barra.locator("a, button").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().toJSON()))) {
    assert(caja.width >= 44 && caja.height >= 44);
  }
  // Costos y márgenes: ni el rótulo aparece para quien no los ve
  if (rol !== "admin") assert.doesNotMatch(await page.locator("main").innerText(), /costo|margen/i);

  // "Más": abre el menú completo, encierra el foco y lo devuelve al cerrar
  await page.click("#mas-opciones");
  assert(await page.locator("#lateral [aria-current=page]").evaluate((el) => el === document.activeElement));
  assert(await page.locator("#principal").evaluate((el) => el.inert));
  await page.keyboard.press("Escape");
  assert(await page.locator("#mas-opciones").evaluate((el) => el === document.activeElement));
  await page.locator("#lateral a").first().waitFor({ state: "hidden" }); // cerrado no recibe foco
  await page.goto("/cuenta");
  assert.match(await page.locator("#mas-opciones").textContent(), /estás en Mi cuenta/);

  // Ninguna pantalla se desplaza de costado y la barra no tapa el final
  const rutas = await page.locator("#lateral .menu a").evaluateAll((as) => as.map((a) => a.getAttribute("href")));
  for (const ruta of rutas) {
    await page.goto(ruta);
    await page.waitForLoadState("networkidle");
    for (const width of [390, 360]) {
      await page.setViewportSize({ width, height: 800 });
      // Contra el ancho pedido: en celular, innerWidth crece junto con la página que desborda
      const sobra = (await page.evaluate(() => document.documentElement.scrollWidth)) - width;
      assert(sobra <= 0, `${rol} ${ruta} a ${width}px: ${sobra}`);
      const tablas = await page.locator(".tabla-contenedor").evaluateAll((els) => els.filter((e) => e.scrollWidth > e.clientWidth + 1).length);
      assert.equal(tablas, 0, `${rol} ${ruta} a ${width}px: tabla desplazable`);
    }
    const libre = await page.evaluate(() => {
      window.scrollTo(0, document.body.scrollHeight);
      return document.getElementById("barra-celular").getBoundingClientRect().top - document.getElementById("contenido").lastElementChild.getBoundingClientRect().bottom;
    });
    assert(libre >= 0, `${rol} ${ruta}: la barra tapa ${-libre}px`);
  }
}

try {
  await Promise.all([graficos(), ...Object.keys(DESTINOS).map(celular)]);
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
