// Buscador de variantes reutilizable (ventas, movimientos): por nombre, SKU o código de barras.
import { api, esCancelado } from "./api.js";
import { estadoCargando } from "./carga.js";
import { atributosTexto, dinero, h } from "./formato.js";
import { aviso, esperar } from "./ui.js";

/**
 * @param {HTMLElement} contenedor
 * @param {(variante: object, producto: object, origen?: {escaneado: boolean}) => (HTMLElement|null|void)} alElegir
 *   Puede devolver el campo al que pasa el foco.
 * @param {{soloConStock?: boolean, etiqueta?: string, escaner?: boolean}} opciones
 *   Con escaner, un código de barras exacto seguido de Enter se elige sin mostrar resultados.
 */
export function selectorVariantes(contenedor, alElegir, { soloConStock = false, etiqueta = "Buscar producto", escaner = false } = {}) {
  const id = `buscar-${Math.random().toString(36).slice(2, 8)}`;
  const entrada = h("input", { id, type: "search", autocomplete: "off", placeholder: "Nombre, SKU o código de barras", "aria-describedby": `${id}-ayuda` });
  const resultados = h("div", { class: "lista-resultados", "aria-live": "polite" });
  contenedor.append(
    h("div", { class: "campo" }, h("label", { for: id, text: etiqueta }), entrada,
      h("p", { class: "ayuda", id: `${id}-ayuda`, text: "SKU o código: desde 2 caracteres. Nombre: palabras de 3 letras o más, en cualquier orden. Con un lector de código de barras, escaneá directo." })),
    resultados,
  );

  let enCurso = null; // AbortController de la búsqueda en vuelo

  const pedir = async (texto, signal) => (await api("GET",
    `/api/v1/variantes?${new URLSearchParams({ q: texto, limite: 20, con_stock: soloConStock ? 1 : 0 })}`, { signal })).data;

  // Una lectura no espera a la anterior: el campo se libera enseguida y se procesan en orden.
  let lecturas = Promise.resolve();
  function leerCodigo() {
    const texto = entrada.value.trim();
    if (texto.length < 2) return;
    buscarAlTipear.cancelar();
    enCurso?.abort();
    enCurso = null;
    entrada.value = "";
    resultados.replaceChildren();
    lecturas = lecturas.then(async () => {
      let falla = `${texto}: ningún producto tiene ese código.`;
      try {
        const v = (await pedir(texto)).find((x) => x.presentacion_escaneada || x.codigo_barras?.toLowerCase() === texto.toLowerCase());
        if (v) { alElegir(v, v.producto, { escaneado: true }); return; }
      } catch (error) {
        falla = `${texto}: ${error.message}`;
      }
      // No era un código: se busca como texto, salvo que ya se esté leyendo otro.
      if (entrada.value) { aviso(falla, "error"); return; }
      entrada.value = texto;
      buscar();
    });
  }

  // Una sola petición: el servidor devuelve cada variante con el nombre de su producto.
  async function buscar() {
    const texto = entrada.value.trim();
    enCurso?.abort(); // la búsqueda anterior ya no sirve: se cancela en el servidor también
    enCurso = null;
    if (texto.length < 2) { resultados.replaceChildren(); return; }
    const controlador = new AbortController();
    enCurso = controlador;
    const indicador = setTimeout(() => resultados.replaceChildren(estadoCargando("Buscando…")), 250);
    try {
      const data = await pedir(texto, controlador.signal);
      if (enCurso !== controlador) return;
      resultados.replaceChildren();
      if (!data.length) {
        resultados.append(h("p", { class: "ayuda", text: soloConStock ? "Sin coincidencias con stock disponible." : "Sin coincidencias." }));
        return;
      }
      // Agrupa por producto respetando el orden del servidor (lo exacto primero).
      const grupos = new Map();
      for (const v of data) {
        if (!grupos.has(v.producto.id)) grupos.set(v.producto.id, { producto: v.producto, variantes: [] });
        grupos.get(v.producto.id).variantes.push(v);
      }
      resultados.append(...[...grupos.values()].map(({ producto, variantes }) => h("div", { class: "resultado" },
        h("strong", { text: producto.nombre }),
        h("ul", { class: "lista" }, variantes.map((v) => h("li", {},
          h("span", {}, h("span", { text: [v.sku, atributosTexto(v.atributos), v.presentacion_escaneada ? `bulto: ${v.presentacion_escaneada.nombre}` : ""].filter(Boolean).join(" · ") }), h("br"),
            h("span", { class: "ayuda", text: `Stock: ${v.stock_actual} · ${dinero(v.precio_venta)}` })),
          h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Agregar",
            "aria-label": `Agregar ${producto.nombre} ${v.sku}`,
            onclick: () => { const destino = alElegir(v, producto); buscarAlTipear.cancelar(); enCurso?.abort(); entrada.value = ""; resultados.replaceChildren(); (destino || entrada).focus(); } })))))));
    } catch (error) {
      if (!esCancelado(error) && enCurso === controlador) resultados.replaceChildren(h("p", { class: "campo-error", role: "alert", text: error.message }));
    } finally {
      clearTimeout(indicador);
    }
  }

  const buscarAlTipear = esperar(buscar, 300);
  entrada.addEventListener("input", buscarAlTipear);
  // Enter (o el lector de código de barras, que termina con Enter) busca sin esperar.
  entrada.addEventListener("keydown", (e) => { if (e.key !== "Enter") return; e.preventDefault(); if (escaner) leerCodigo(); else buscarAlTipear.ahora(); });
  return { foco: () => entrada.focus() };
}
