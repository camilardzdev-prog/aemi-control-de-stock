// Formato de importes, fechas y armado seguro de elementos (siempre textContent, nunca innerHTML).
import { aTexto } from "./decimal.js";

const panel = document.getElementById("panel");
export const MONEDA = panel?.dataset.moneda || "ARS";
export const PERMISOS = new Set((panel?.dataset.permisos || "").split(" ").filter(Boolean));
export const puede = (permiso) => PERMISOS.has(permiso);

const formatoDinero = new Intl.NumberFormat("es-AR", { style: "currency", currency: MONEDA });
const formatoCorto = new Intl.NumberFormat("es-AR", { style: "currency", currency: MONEDA, currencyDisplay: "narrowSymbol", notation: "compact", maximumFractionDigits: 1 });
const formatoNumero = new Intl.NumberFormat("es-AR");
const formatoFecha = new Intl.DateTimeFormat("es-AR", { dateStyle: "short", timeStyle: "short" });

// Intl.NumberFormat acepta texto decimal: se formatea el valor exacto, sin convertir a float.
export const dinero = (valor) => {
  if (valor === null || valor === undefined || valor === "") return "—";
  return formatoDinero.format(typeof valor === "bigint" ? aTexto(valor) : String(valor));
};
/** Importe abreviado ("$ 80 mil"): solo para los ejes de los gráficos. */
export const dineroCorto = (valor) => formatoCorto.format(valor);
export const numero = (valor) => (valor === null || valor === undefined ? "—" : formatoNumero.format(Number(valor)));
// Los espacios de "11:28 a. m." son duros: en una columna angosta se parte entre la fecha y la hora.
export const fechaHora = (iso) => (iso ? formatoFecha.format(new Date(iso)).replace(/\s(?=[ap]\.)|(?<=[ap]\.)\s/g, "\u00a0") : "—");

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

export const MEDIOS_PAGO = { efectivo: "Efectivo", transferencia: "Transferencia", debito: "Débito", credito: "Crédito", otro: "Otro", cuenta_corriente: "Cuenta corriente" };
/** Opciones para cobrar en el momento: [valor, texto]. */
export const PAGOS_AL_CONTADO = Object.entries(MEDIOS_PAGO).filter(([valor]) => valor !== "cuenta_corriente");

export function atributosTexto(atributos) {
  return Object.entries(atributos || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
}

/** Fila de tabla. Con `clave` queda marcada (data-clave) para reemplazarla sola después. */
export function filaTabla(columnas, fila, clave) {
  return h("tr", { role: "row", "data-clave": clave ? clave(fila) : null },
    columnas.map((c) => h("td", { role: "cell", class: c.numero ? "numero" : null, "data-titulo": c.titulo || null }, c.celda(fila))));
}

// Los roles se declaran porque en pantallas angostas las filas dejan de ser display: table-row.
function armazonTabla(columnas, cuerpo, clase) {
  return h("div", { class: `tabla-contenedor ${clase}` },
    h("table", { class: "tabla", role: "table" },
      h("thead", {}, h("tr", {}, columnas.map((c) => h("th", { scope: "col", class: c.numero ? "numero" : null, text: c.titulo })))),
      cuerpo));
}

/**
 * Tabla accesible. columnas: [{titulo, celda: (fila) => texto|Node, numero?: bool}]
 * clave: (fila) => id, para poder reemplazar una fila sin redibujar la tabla (reemplazarFila).
 */
export function tabla(columnas, filas, { vacio = "Sin resultados.", clave } = {}) {
  if (!filas.length) return h("p", { class: "vacio", text: vacio });
  return armazonTabla(columnas, h("tbody", {}, filas.map((f) => filaTabla(columnas, f, clave))), "tabla-fichas");
}

/** Reemplaza solo la fila con esa clave (por ejemplo, una venta recién anulada). */
export function reemplazarFila(zona, columnas, fila, clave) {
  const actual = zona.querySelector(`tr[data-clave="${CSS.escape(String(clave(fila)))}"]`);
  if (!actual) return false;
  actual.replaceWith(filaTabla(columnas, fila, clave));
  return true;
}

/**
 * Tabla que se actualiza de a una fila (carrito, ítems de un movimiento): agregar, cambiar
 * o quitar un elemento toca solo su fila, sin redibujar el resto ni perder el foco.
 */
export function tablaViva(zona, columnas, { clave, vacio = "Sin elementos." }) {
  const filas = new Map();
  const cuerpo = h("tbody");
  const completa = armazonTabla(columnas, cuerpo, "tabla-viva");
  const textoVacio = h("p", { class: "vacio", text: vacio });
  const mostrar = () => {
    const objetivo = filas.size ? completa : textoVacio;
    if (zona.firstChild !== objetivo || zona.childNodes.length !== 1) zona.replaceChildren(objetivo);
  };
  mostrar();
  return {
    poner(fila) {
      const k = clave(fila);
      const nueva = filaTabla(columnas, fila, clave);
      const vieja = filas.get(k);
      if (vieja) vieja.replaceWith(nueva);
      else cuerpo.append(nueva);
      filas.set(k, nueva);
      mostrar();
      return nueva;
    },
    quitar(k) {
      filas.get(k)?.remove();
      filas.delete(k);
      mostrar();
    },
    vaciar() {
      cuerpo.replaceChildren();
      filas.clear();
      mostrar();
    },
    fila: (k) => filas.get(k),
  };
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
