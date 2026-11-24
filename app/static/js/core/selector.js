// Buscador de variantes reutilizable (ventas, movimientos): por nombre, SKU o código de barras.
import { api } from "./api.js";
import { atributosTexto, dinero, h } from "./formato.js";

/**
 * @param {HTMLElement} contenedor
 * @param {(variante: object, producto: object) => void} alElegir
 * @param {{soloConStock?: boolean, etiqueta?: string}} opciones
 */
export function selectorVariantes(contenedor, alElegir, { soloConStock = false, etiqueta = "Buscar producto" } = {}) {
  const id = `buscar-${Math.random().toString(36).slice(2, 8)}`;
  const entrada = h("input", { id, type: "search", autocomplete: "off", placeholder: "Nombre, SKU o código de barras", "aria-describedby": `${id}-ayuda` });
  const resultados = h("div", { class: "lista-resultados", "aria-live": "polite" });
  contenedor.append(
    h("div", { class: "campo" }, h("label", { for: id, text: etiqueta }), entrada,
      h("p", { class: "ayuda", id: `${id}-ayuda`, text: "Escribí al menos 2 letras. Con un lector de código de barras, escaneá directo." })),
    resultados,
  );

  let temporizador;
  let consultaActual = 0;

  async function buscar() {
    const texto = entrada.value.trim();
    resultados.replaceChildren();
    if (texto.length < 2) return;
    const numeroConsulta = ++consultaActual;
    try {
      const { data } = await api("GET", `/api/v1/productos?${new URLSearchParams({ q: texto, por_pagina: 8 })}`);
      if (numeroConsulta !== consultaActual) return;
      if (!data.length) { resultados.append(h("p", { class: "ayuda", text: "Sin coincidencias." })); return; }
      for (const producto of data) {
        const { data: detalle } = await api("GET", `/api/v1/productos/${producto.id}`);
        if (numeroConsulta !== consultaActual) return;
        const variantes = detalle.variantes.filter((v) => v.activo && (!soloConStock || v.stock_actual > 0));
        resultados.append(h("div", { class: "resultado" },
          h("strong", { text: detalle.nombre }),
          variantes.length
            ? h("ul", { class: "lista" }, variantes.map((v) => h("li", {},
                h("span", {}, h("span", { text: [v.sku, atributosTexto(v.atributos)].filter(Boolean).join(" · ") }), h("br"),
                  h("span", { class: "ayuda", text: `Stock: ${v.stock_actual} · ${dinero(v.precio_venta)}` })),
                h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Agregar",
                  "aria-label": `Agregar ${detalle.nombre} ${v.sku}`,
                  onclick: () => { alElegir(v, detalle); entrada.value = ""; resultados.replaceChildren(); entrada.focus(); } }))))
            : h("p", { class: "ayuda", text: soloConStock ? "Sin stock disponible." : "Sin variantes activas." })));
      }
    } catch (error) {
      resultados.append(h("p", { class: "campo-error", text: error.message }));
    }
  }

  entrada.addEventListener("input", () => { clearTimeout(temporizador); temporizador = setTimeout(buscar, 300); });
  entrada.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(temporizador); buscar(); } });
  return { foco: () => entrada.focus() };
}
