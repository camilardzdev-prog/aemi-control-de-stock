// Recorridos completos en un navegador real contra la aplicación y MySQL de prueba. Lo ejecuta
// tests/mysql/test_navegador_db.py, que levanta el servidor, prepara los datos ficticios y
// comprueba después la base. Las fallas de red se simulan interceptando la solicitud; en una
// "respuesta perdida" el servidor SÍ la procesa y el navegador nunca recibe el resultado.
import assert from "node:assert/strict";

const { chromium } = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const { BASE, EMAIL, CLAVE, CLIENTE } = process.env;
const navegador = await chromium.launch({ channel: process.env.NAVEGADOR || "msedge", headless: true });
const salida = {};

try {
  const contexto = await navegador.newContext({ baseURL: BASE, locale: "es-AR" });
  const page = await contexto.newPage();
  page.setDefaultTimeout(8000);
  const errores = [];
  page.on("pageerror", (e) => errores.push(e.message));
  page.on("dialog", (d) => (d.type() === "beforeunload" ? d.accept() : d.dismiss()));

  // Sin redirección abierta: el navegador lee "/<tab>/sitio" como "//sitio".
  await page.goto("/login?siguiente=/%09/sitio-externo.example");
  await page.evaluate(() => { document.getElementById("form-login").dataset.siguiente = "/\t/sitio-externo.example"; });
  await page.fill("[name=email]", EMAIL);
  await page.fill("[name=password]", CLAVE);
  await page.click("[type=submit]");
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
  assert.equal(new URL(page.url()).origin, BASE);

  // Solicitudes propias (como otro usuario que cambia precios mientras tanto).
  const pedir = (metodo, ruta, cuerpo) => page.evaluate(async ([m, r, c]) => {
    const { api, nuevaClave } = await import(document.querySelector('script[src*="/js/pages/"]').src.replace(/pages\/.*/, "core/api.js"));
    return api(m, r, { cuerpo: c, clave: m === "GET" ? undefined : nuevaClave() });
  }, [metodo, ruta, cuerpo]);
  const texto = (sel) => page.locator(sel).innerText();
  const listo = (sel) => page.waitForSelector(`${sel}:enabled`);

  async function escanear(codigo) {
    await page.fill("#buscador input", codigo);
    await page.press("#buscador input", "Enter");
    await page.click("#buscador button");
  }
  const PRESENTACIONES = "**/api/v1/variantes/*/presentaciones*";
  const demorar = (ms) => page.route(PRESENTACIONES, async (r) => { await new Promise((ok) => setTimeout(ok, ms)); await r.continue(); });
  const cortar = () => page.route(PRESENTACIONES, (r) => r.abort());
  async function perderRespuesta(ruta) {
    await page.route(ruta, async (r) => {
      if (r.request().method() !== "POST") return r.fallback();
      await r.fetch(); // el servidor la procesa completa
      await r.abort("connectionreset");
      await page.unroute(ruta);
    });
  }

  // ---------------------------------------------------------------- bultos
  await page.goto("/ventas");
  await demorar(1500);
  await escanear("BULTO-12");
  await page.fill(".cantidad", "5"); // antes de que carguen las presentaciones
  assert.equal(await texto(".equivalencia"), "= 60 u.");
  await page.waitForFunction(() => document.querySelectorAll(".unidad option").length === 3);
  assert.equal(await page.inputValue(".unidad"), String(await page.locator(".unidad option:checked").getAttribute("value")));
  assert.match(await texto(".unidad option:checked"), /x12/);
  assert.equal(await texto(".equivalencia"), "= 60 u.");
  await listo("#confirmar");
  assert.equal(await texto(".subtotal-linea"), await texto("#total")); // una sola línea
  await page.click("#confirmar");
  await page.waitForSelector("#carrito .vacio");
  salida.ventaBultos = (await pedir("GET", "/api/v1/ventas?por_pagina=1")).data[0].id;
  await page.unroute(PRESENTACIONES);

  await page.goto("/pedidos");
  await cortar();
  await escanear("BULTO-12");
  await page.fill(".cantidad", "5");
  assert.equal(await texto(".equivalencia"), "= 60 u.");
  await page.waitForSelector("text=No se pudieron cargar los bultos");
  // editar deshabilita en el acto, sin esperar los 250 ms
  await listo("#guardar-pedido");
  assert(await page.evaluate(() => {
    const e = document.querySelector(".cantidad");
    e.value = "4"; e.dispatchEvent(new Event("input"));
    return document.getElementById("guardar-pedido").disabled;
  }));
  await page.fill(".cantidad", "5");
  await listo("#guardar-pedido");
  // formulario bloqueado y un solo envío aunque la respuesta demore
  let envios = 0;
  await page.route("**/api/v1/pedidos", async (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    envios += 1;
    await new Promise((ok) => setTimeout(ok, 700));
    return r.continue();
  });
  await page.click("#guardar-pedido");
  assert(await page.locator("#bloque-nuevo").evaluate((el) => el.inert));
  await page.evaluate(() => document.getElementById("form-pedido").requestSubmit());
  await page.waitForSelector("#items .vacio");
  assert.equal(envios, 1);
  await page.unroute("**/api/v1/pedidos");
  salida.pedidoBultos = (await pedir("GET", "/api/v1/pedidos?por_pagina=1")).data[0].id;

  await page.unroute(PRESENTACIONES);
  await page.goto("/compras");
  await cortar();
  await escanear("BULTO-12");
  await page.fill(".cantidad", "5");
  await page.fill(".importe", "40,25");
  await page.selectOption("#c-proveedor", { index: 1 });
  await page.waitForSelector("text=No se pudieron cargar los bultos");
  await page.unroute(PRESENTACIONES);
  await page.click("text=Reintentar"); // recupera los bultos sin perder la cantidad
  await page.waitForFunction(() => document.querySelectorAll(".unidad option").length === 3);
  assert.equal(await texto(".equivalencia"), "= 60 u.");
  await listo("#registrar");
  await page.click("#registrar");
  await page.waitForSelector("#items .vacio");
  salida.compraBultos = (await pedir("GET", "/api/v1/compras?por_pagina=1")).data[0].id;

  // ---------------------------------------------------------------- respuesta perdida
  const ventas = async () => (await pedir("GET", "/api/v1/ventas?por_pagina=1")).meta.total;
  await page.goto("/ventas");
  let antes = await ventas();
  await escanear("GAS-1");
  await listo("#confirmar");
  await perderRespuesta("**/api/v1/ventas");
  await page.click("#confirmar");
  await page.waitForSelector("#error-venta:visible");
  assert.match(await texto("#error-venta"), /No sabemos si la operación llegó a registrarse/);
  await listo("#confirmar");
  await page.click("#confirmar"); // mismo carrito: devuelve la venta original
  await page.waitForSelector("#carrito .vacio");
  assert.match(await texto("#toasts"), /ya había quedado registrada/);
  assert.equal(await ventas(), antes + 1);

  antes = await ventas();
  await escanear("GAS-1");
  await listo("#confirmar");
  await perderRespuesta("**/api/v1/ventas");
  await page.click("#confirmar");
  await page.waitForSelector("#error-venta:visible");
  await page.fill(".cantidad", "3"); // edita el carrito antes de reintentar
  await listo("#confirmar");
  await page.click("#confirmar");
  await page.waitForSelector("#error-venta >> text=Vaciar la carga");
  assert.match(await texto("#error-venta"), /La venta V-\d+ por \$\s?100,00 ya había quedado registrada/);
  assert(await page.locator("#confirmar").isDisabled());
  assert.equal(await ventas(), antes + 1);
  await page.click("text=Vaciar la carga");
  await page.waitForSelector("#carrito .vacio");
  assert.equal(await ventas(), antes + 1);

  // Anular con respuesta perdida y reintentar
  await perderRespuesta("**/api/v1/ventas/*/anular");
  await page.click("#lista button:has-text('Anular')");
  await page.fill("#a-motivo", "Prueba de corte");
  await page.click("#form-anular [type=submit]");
  await page.waitForSelector("#toasts .toast-error");
  await page.fill("#a-motivo", "Prueba de corte, otro motivo");
  await page.click("#form-anular [type=submit]");
  await page.waitForSelector("text=ya había quedado anulada");

  // ---------------------------------------------------------------- convertir
  await page.goto("/pedidos");
  await page.click("#lista .boton-enlace");
  await page.click("text=Convertir en venta");
  assert.match(await texto("dialog form .total-grande"), /6\.000,00/);
  await pedir("PATCH", `/api/v1/variantes/${process.env.VARIANTE}`, { precio_venta: "110.00" });
  await page.check("dialog [name=recalcular]");
  await page.waitForFunction(() => /6\.600,00/.test(document.querySelector("dialog form .total-grande").textContent));
  await page.fill("dialog [name=descuento]", "100.50");
  assert.match(await texto("dialog form .total-grande"), /6\.499,50/);
  // cambia otra vez con el diálogo abierto: no se registra sin un nuevo consentimiento
  await pedir("PATCH", `/api/v1/variantes/${process.env.VARIANTE}`, { precio_venta: "120.00" });
  antes = await ventas();
  await page.click("dialog [type=submit]");
  await page.waitForSelector("dialog .alerta-error:visible");
  assert.match(await texto("dialog .alerta-error"), /pasó de .*6\.499,50 a .*7\.099,50/);
  assert.equal(await ventas(), antes);
  await page.waitForFunction(() => /7\.099,50/.test(document.querySelector("dialog form .total-grande").textContent));
  assert.equal(await page.inputValue("dialog [name=descuento]"), "100.50"); // conserva lo ingresado
  await page.click("dialog [type=submit]");
  await page.waitForSelector("dialog", { state: "detached" });
  assert.equal(await ventas(), antes + 1);

  // ---------------------------------------------------------------- cobro: punto decimal y corte
  await page.goto("/clientes");
  await page.click(`text=${CLIENTE}`);
  await page.click("text=Registrar cobro");
  await page.fill("dialog [name=importe]", "1500.50");
  await perderRespuesta("**/api/v1/cobros");
  const cobrar = "dialog form [type=submit]";
  await page.click(cobrar);
  await page.waitForSelector("dialog .alerta-error:visible");
  await page.keyboard.press("Escape"); // cierra sin saber si se registró y vuelve a cargarlo
  await page.click("text=Registrar cobro");
  await page.fill("dialog [name=importe]", "1500,50");
  await page.click(cobrar);
  await page.waitForSelector("text=ya había quedado registrado");

  // ---------------------------------------------------------------- políticas y reservas
  await page.goto("/configuracion");
  await page.waitForFunction(() => document.querySelector("#form-negocio [name=nombre]").value !== "" || document.querySelector("#po-descuento"));
  await page.waitForLoadState("networkidle");
  assert.equal(await page.inputValue("#po-descuento"), ""); // sin tope hasta que se configure
  await page.fill("#po-descuento", "120");
  await page.click("#form-politicas [type=submit]");
  await page.waitForSelector("[data-error=descuento_maximo_porcentaje]:visible");
  await page.fill("#po-descuento", "12,5");
  await page.click("#form-politicas [type=submit]");
  await page.waitForSelector("text=Políticas guardadas");
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#po-descuento").value === "12,50");
  await pedir("PUT", "/api/v1/configuracion/politicas", { descuento_maximo_porcentaje: null, liberar_reservas_vencidas: false });

  const reservado = await pedir("POST", "/api/v1/pedidos", { items: [{ variante_id: Number(process.env.VARIANTE), cantidad: 239 }], reservar: true });
  await page.goto("/movimientos");
  await page.selectOption("[name=tipo]", "perdida");
  await escanear("GAS-1");
  await page.fill("[name=motivo]", "Rotura de prueba");
  await listo("#registrar");
  await page.click("#registrar");
  await page.waitForSelector("text=Quedó menos stock que lo reservado");
  await pedir("POST", `/api/v1/pedidos/${reservado.data.id}/liberar`, {});

  assert.deepEqual(errores, []);
  console.log(JSON.stringify(salida));
} finally {
  await navegador.close();
}
