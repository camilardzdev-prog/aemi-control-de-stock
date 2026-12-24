// Lo que comparten las pruebas en un navegador real: abrirlo e iniciar sesión con cada rol.
const { chromium } = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const { BASE, CLAVE } = process.env;
const ROLES = JSON.parse(process.env.ROLES); // {rol: email}

export const CELULAR = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
export const errores = []; // excepciones de JavaScript de cualquier página
export const navegador = await chromium.launch({ channel: process.env.NAVEGADOR || "msedge", headless: true });

export async function entrar(rol, opciones) {
  const contexto = await navegador.newContext({ baseURL: BASE, locale: "es-AR", ...opciones });
  const page = await contexto.newPage();
  page.setDefaultTimeout(8000);
  page.on("pageerror", (e) => errores.push(`${rol}: ${e.message}`));
  await page.goto("/login");
  await ingresar(page, rol);
  return page;
}

/** true si algo queda fuera de la vista a lo ancho: en la página o dentro de una tabla. */
export const desborda = (page) => page.evaluate(() => [document.documentElement, ...document.querySelectorAll(".tabla-viva")]
  .some((el) => el.scrollWidth > el.clientWidth + 1));

/**
 * Deja la sesión vencida: sin la cookie, el servidor responde lo mismo. Una respuesta en camino
 * vuelve a dejarla, así que se insiste hasta que no reaparece.
 */
export async function vencerSesion(page) {
  do {
    await page.context().clearCookies();
    await page.waitForTimeout(500);
  } while ((await page.context().cookies()).length);
}

/** Completa la pantalla de ingreso, también cuando la sesión venció a mitad de un recorrido. */
export async function ingresar(page, rol) {
  await page.fill("[name=email]", ROLES[rol]);
  await page.fill("[name=password]", CLAVE);
  await page.click("[type=submit]");
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
  await page.waitForLoadState("networkidle");
}
