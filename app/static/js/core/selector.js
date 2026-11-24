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
      h("p", { class: "ayuda", id: `${id}-ayuda`, text: "SKU o código: desde 2 caracteres. Nombre: palabras de 3 letras o más, en cualquier orden. Con un lector de código de barras, escaneá directo." })),
    resultados,
  );

  let temporizador;
  let consultaActual = 0;

  // Una sola petición: el servidor devuelve cada variante con el nombre de su producto
  // (antes se pedía el detalle de cada producto encontrado, uno por uno).
  async function buscar() {
    const texto = entrada.value.trim();
    resultados.replaceChildren();
    if (texto.length < 2) return;
    const numeroConsulta = ++consultaActual;
    try {
      const parametros = new URLSearchParams({ q: texto, limite: 20, con_stock: soloConStock ? 1 : 0 });
      const { data } = await api("GET", `/api/v1/variantes?${parametros}`);
      if (numeroConsulta !== consultaActual) return;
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
          h("span", {}, h("span", { text: [v.sku, atributosTexto(v.atributos)].filter(Boolean).join(" · ") }), h("br"),
            h("span", { class: "ayuda", text: `Stock: ${v.stock_actual} · ${dinero(v.precio_venta)}` })),
          h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Agregar",
            "aria-label": `Agregar ${producto.nombre} ${v.sku}`,
            onclick: () => { alElegir(v, producto); entrada.value = ""; resultados.replaceChildren(); entrada.focus(); } })))))));
    } catch (error) {
      if (numeroConsulta === consultaActual) resultados.append(h("p", { class: "campo-error", text: error.message }));
    }
  }

  entrada.addEventListener("input", () => { clearTimeout(temporizador); temporizador = setTimeout(buscar, 300); });
  entrada.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(temporizador); buscar(); } });
  return { foco: () => entrada.focus() };
}
