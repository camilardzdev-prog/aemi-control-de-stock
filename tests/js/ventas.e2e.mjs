// Ejecutar con Node, playwright-core y Edge. Todas las solicitudes se interceptan.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
const { chromium } = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const browser = await chromium.launch({channel:process.env.NAVEGADOR || "msedge", headless:true});
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);
  const errores = [];
  page.on("pageerror", e => errores.push(e.message));
  const plantilla = await readFile("app/templates/paginas/ventas.html", "utf8");
  const contenido = plantilla.split("{% block contenido %}")[1].split("{% endblock %}")[0];
  const html = '<main id="panel" data-permisos="ventas.registrar">' + contenido +
    '</main><script type="module" src="/js/pages/ventas.js"></script>';
  let ventas = 0, enviado, soltar, liberarPrecio;
  const espera = new Promise(resolve => {soltar = resolve;});
  const demora = new Promise(resolve => {liberarPrecio = resolve;});
  let consultas = 0, llego;
  const cotizando = new Promise(resolve => {llego = resolve;});
  await page.route("**/*", async route => {
    const req = route.request(), ruta = new URL(req.url()).pathname;
    if (ruta === "/") return route.fulfill({contentType:"text/html; charset=utf-8", body:html});
    if (ruta.startsWith("/js/")) return route.fulfill({path:"app/static"+ruta,contentType:"text/javascript"});
    let data = [];
    if (ruta === "/api/v1/variantes") data = [{id:1,sku:"ABC",precio_venta:"10.00",stock_actual:10,atributos:{},producto:{id:1,nombre:"Prueba"}}];
    if (ruta === "/api/v1/ventas/cotizar") {
      const cantidad = req.postDataJSON().items[0].cantidad;
      consultas++;
      if (cantidad === 2) { llego(); await demora; }
      data = {subtotal:(cantidad*10).toFixed(2),items:[{variante_id:1,precio_unitario:"10.00",disponible:10}]};
    }
    if (ruta === "/api/v1/ventas" && req.method() === "POST") {
      ventas++;
      enviado = req.postDataJSON();
      await espera;
      data = {comprobante:"V1",total:"30.00"};
    }
    return route.fulfill({json:{data,meta:{pagina:1,paginas:1,total:0}}});
  });
  await page.goto("http://127.0.0.1/");
  await page.fill("#buscador input","ABC");
  await page.click("#buscador button");
  await page.waitForSelector("#confirmar:enabled");
  const editar = n => page.evaluate(n => {
    const input = document.querySelector(".cantidad");
    input.value = n;
    input.dispatchEvent(new Event("input"));
    document.getElementById("form-venta").requestSubmit();
    return document.getElementById("confirmar").disabled;
  }, n);
  assert(await editar(2));
  await cotizando; // la respuesta queda demorada
  assert.equal(consultas,2);
  assert(await editar(3));
  liberarPrecio();
  await page.waitForSelector("#confirmar:enabled");
  assert.equal(ventas,0);
  await page.click("#confirmar");
  assert(await page.locator("#bloque-nueva").evaluate(el => el.inert));
  await page.evaluate(() => document.getElementById("form-venta").requestSubmit());
  soltar();
  await page.waitForFunction(() => !document.getElementById("bloque-nueva").inert);
  assert.equal(ventas,1);
  assert.equal(enviado.total_esperado,"30.00");
  assert.equal(enviado.items[0].cantidad,3);
  assert.equal(await page.locator(".cantidad").count(),0);
  assert.deepEqual(errores,[]);
  console.log("OK: cotización tardía, bloqueo y venta única.");
} finally { await browser.close(); }
