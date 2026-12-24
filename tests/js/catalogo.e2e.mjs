// El catálogo exportado se vuelve a subir tal cual, y la revisión muestra los importes que leyó.
import assert from "node:assert/strict";

import { CELULAR, entrar, errores, navegador } from "./navegador.mjs";

const revisar = async (page, name, buffer) => {
  await page.setInputFiles("#i-archivo", { name, mimeType: "application/octet-stream", buffer });
  await page.click("#form-importar [type=submit]");
  await page.getByText("Resultado de la revisión").waitFor();
  return page.innerText("#resultado");
};

try {
  const page = await entrar("admin", CELULAR);
  await page.goto("/importacion", { waitUntil: "networkidle" });
  for (const formato of ["xlsx", "csv"]) {
    const archivo = await page.request.get(`/api/v1/exportaciones/productos?formato=${formato}`);
    const texto = await revisar(page, `catalogo.${formato}`, await archivo.body());
    assert.match(texto, /ya está cargado igual: no hay nada para importar/);
    assert.equal(await page.getByRole("button", { name: /^(Confirmar importación|Importar solo)/ }).count(), 0);
  }

  const filas = [
    "nombre;sku;precio_compra;precio_venta",
    "Con miles;CAT-1;1.000,50;2000,50",
    "Bonificado;CAT-2;1;0",
    "Ambiguo;CAT-3;1;1.000",
  ].join("\n");
  const texto = await revisar(page, "nuevos.csv", Buffer.from(filas));
  assert.match(texto, /1\.000,50/);
  assert.match(texto, /2\.000,50/);
  assert.match(texto, /1 variante queda con precio de venta \$ 0/);
  assert.match(texto, /escribí 1000, sin el punto de los miles/);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "se desborda a 390 px");

  let pregunta = "";
  page.once("dialog", (d) => { pregunta = d.message(); d.accept(); });
  await page.getByRole("button", { name: /^Importar solo las filas válidas \(2\)/ }).click();
  await page.getByText(/Listo: se crearon 2 producto/).waitFor();
  assert.match(pregunta, /precio de venta \$ 0/);
  assert.deepEqual(errores, []);
} finally {
  await navegador.close();
}
