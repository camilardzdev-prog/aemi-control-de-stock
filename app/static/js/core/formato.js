// Formato de importes, fechas y armado seguro de elementos (siempre textContent, nunca innerHTML).
import { aTexto } from "./decimal.js";

const panel = document.getElementById("panel");
export const MONEDA = panel?.dataset.moneda || "ARS";
export const PERMISOS = new Set((panel?.dataset.permisos || "").split(" ").filter(Boolean));
export const puede = (permiso) => PERMISOS.has(permiso);

const formatoDinero = new Intl.NumberFormat("es-AR", { style: "currency", currency: MONEDA });
const formatoNumero = new Intl.NumberFormat("es-AR");
const formatoFecha = new Intl.DateTimeFormat("es-AR", { dateStyle: "short", timeStyle: "short" });

// Intl.NumberFormat acepta texto decimal: se formatea el valor exacto, sin convertir a float.
export const dinero = (valor) => {
  if (valor === null || valor === undefined || valor === "") return "—";
  return formatoDinero.format(typeof valor === "bigint" ? aTexto(valor) : String(valor));
};
export const numero = (valor) => (valor === null || valor === undefined ? "—" : formatoNumero.format(Number(valor)));
export const fechaHora = (iso) => (iso ? formatoFecha.format(new Date(iso)) : "—");

/** h("div", {class: "x", text: "hola"}, ...hijos) */
export function h(etiqueta, atributos = {}, ...hijos) {
  const el = document.createElement(etiqueta);
  for (const [clave, valor] of Object.entries(atributos)) {
    if (valor === undefined || valor === null || valor === false) continue;
    if (clave === "text") el.textContent = valor;
    else if (clave === "class") el.className = valor;
    else if (clave.startsWith("on")) el.addEventListener(clave.slice(2), valor);
    else el.setAttribute(clave, valor === true ? "" : valor);
  }
  for (const hijo of hijos.flat()) {
    if (hijo === null || hijo === undefined || hijo === false) continue;
    el.append(hijo instanceof Node ? hijo : document.createTextNode(String(hijo)));
  }
  return el;
}

export function insignia(estado) {
  const textos = { agotado: "Agotado", bajo: "Stock bajo", normal: "Normal", anulada: "Anulada", confirmada: "Confirmada" };
  return h("span", { class: `insignia insignia-${estado}`, text: textos[estado] || estado });
}

export function atributosTexto(atributos) {
  return Object.entries(atributos || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
}

/** Tabla accesible. columnas: [{titulo, celda: (fila) => texto|Node, numero?: bool}] */
export function tabla(columnas, filas, { vacio = "Sin resultados." } = {}) {
  if (!filas.length) return h("p", { class: "vacio", text: vacio });
  return h(
    "div",
    { class: "tabla-contenedor" },
    h(
      "table",
      { class: "tabla" },
      h("thead", {}, h("tr", {}, columnas.map((c) => h("th", { scope: "col", class: c.numero ? "numero" : null, text: c.titulo })))),
      h(
        "tbody",
        {},
        filas.map((f) => h("tr", {}, columnas.map((c) => h("td", { class: c.numero ? "numero" : null }, c.celda(f))))),
      ),
    ),
  );
}

export function paginacion(meta, alCambiar) {
  if (!meta || meta.paginas <= 1) return h("div", { class: "paginacion", text: meta ? `${meta.total} resultado(s)` : "" });
  return h(
    "div",
    { class: "paginacion" },
    h("span", { text: `Página ${meta.pagina} de ${meta.paginas} · ${meta.total} resultado(s)` }),
    h(
      "div",
      { class: "acciones" },
      h("button", { type: "button", class: "boton boton-secundario boton-chico", disabled: meta.pagina <= 1, onclick: () => alCambiar(meta.pagina - 1), text: "Anterior" }),
      h("button", { type: "button", class: "boton boton-secundario boton-chico", disabled: meta.pagina >= meta.paginas, onclick: () => alCambiar(meta.pagina + 1), text: "Siguiente" }),
    ),
  );
}

export function mostrarErrores(formulario, error) {
  formulario.querySelectorAll(".campo-error").forEach((e) => { e.hidden = true; e.textContent = ""; });
  formulario.querySelectorAll("[aria-invalid]").forEach((e) => e.removeAttribute("aria-invalid"));
  const campos = error?.campos || {};
  for (const [nombre, mensajes] of Object.entries(campos)) {
    const input = formulario.querySelector(`[name="${CSS.escape(nombre)}"]`);
    const destino = formulario.querySelector(`[data-error="${CSS.escape(nombre)}"]`);
    const texto = Array.isArray(mensajes) ? mensajes.join(" ") : typeof mensajes === "string" ? mensajes : "Revisá este dato.";
    if (input) input.setAttribute("aria-invalid", "true");
    if (destino) { destino.textContent = texto; destino.hidden = false; }
  }
}

export function consulta(parametros) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(parametros)) if (v !== "" && v !== null && v !== undefined) p.set(k, v);
  return p.toString();
}
