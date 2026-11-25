// Formularios en diálogo reutilizables (alta y edición en todas las pantallas).
//
// - Arma el <dialog> con etiquetas, ayudas y lugar para el error de cada campo (accesible:
//   cada control tiene su <label>, los errores se anuncian y el foco va al primer campo).
// - Una clave de idempotencia por apertura: reintentar "Guardar" no duplica nada.
// - Los errores de la API se muestran junto a cada campo (mostrarErrores) y arriba.
// - Todo se crea con textContent: nada se interpreta como HTML (CSP estricta).
import { ErrorApi, nuevaClave } from "./api.js";
import { h, mostrarErrores } from "./formato.js";
import { ocupado } from "./ui.js";

let contador = 0;

/**
 * @typedef {object} Campo
 * @property {string} nombre
 * @property {string} etiqueta
 * @property {"text"|"email"|"password"|"number"|"textarea"|"select"|"checkbox"|"file"} [tipo]
 * @property {Array<[string, string]>} [opciones]  para select: [valor, texto]
 * @property {any} [valor]
 * @property {boolean} [requerido]
 * @property {string} [ayuda]
 * @property {object} [atributos]  atributos extra del control (maxlength, inputmode, accept…)
 */

function control(c, id) {
  const attrs = { id, name: c.nombre, required: c.requerido || null, ...(c.atributos || {}) };
  if (c.tipo === "textarea") return h("textarea", attrs, c.valor ?? "");
  if (c.tipo === "select") {
    return h("select", attrs, (c.opciones || []).map(([valor, texto]) =>
      h("option", { value: valor, selected: String(c.valor ?? "") === String(valor) || null, text: texto })));
  }
  if (c.tipo === "checkbox") return h("input", { ...attrs, type: "checkbox", checked: c.valor ? true : null });
  return h("input", { ...attrs, type: c.tipo || "text", value: c.tipo === "file" || c.valor == null ? null : c.valor });
}

function bloque(c, prefijo) {
  const id = `${prefijo}-${c.nombre}`;
  const error = h("p", { class: "campo-error", id: `${id}-error`, "data-error": c.nombre, hidden: true });
  const ayuda = c.ayuda ? h("p", { class: "ayuda", id: `${id}-ayuda`, text: c.ayuda }) : null;
  const entrada = control(c, id);
  entrada.setAttribute("aria-describedby", [ayuda && `${id}-ayuda`, `${id}-error`].filter(Boolean).join(" "));
  if (c.tipo === "checkbox") {
    return h("div", { class: "campo campo-check" }, h("label", { for: id }, entrada, ` ${c.etiqueta}`), ayuda, error);
  }
  return h("div", { class: "campo" }, h("label", { for: id, text: c.etiqueta }), entrada, ayuda, error);
}

function leer(form, campos) {
  const datos = {};
  for (const c of campos) {
    const el = form.elements.namedItem(c.nombre);
    if (!el) continue;
    if (c.tipo === "checkbox") datos[c.nombre] = el.checked;
    else if (c.tipo === "file") datos[c.nombre] = el.files?.[0] || null;
    else if (c.tipo === "number") datos[c.nombre] = el.value.trim() === "" ? null : Number(el.value);
    else datos[c.nombre] = el.value.trim();
  }
  return datos;
}

/**
 * Abre un formulario en diálogo.
 * @param {{titulo: string, campos: Campo[], textoBoton?: string, intro?: Node|string,
 *          alGuardar: (datos: object, clave: string) => Promise<void>, peligro?: boolean}} opciones
 *   alGuardar recibe los datos leídos y la clave de idempotencia. Si lanza un error, el
 *   diálogo queda abierto mostrándolo; si termina bien, se cierra.
 */
export function abrirFormulario({ titulo, campos, textoBoton = "Guardar", intro, alGuardar, peligro = false }) {
  const prefijo = `dlg${++contador}`;
  const errorGeneral = h("p", { class: "alerta alerta-error", role: "alert", hidden: true });
  const boton = h("button", { type: "submit", class: `boton ${peligro ? "boton-peligro" : "boton-primario"}` },
    h("span", { class: "boton-texto", text: textoBoton }));
  const dialogo = h("dialog", { class: "dialogo", "aria-labelledby": `${prefijo}-titulo` });
  const cerrar = () => dialogo.close();
  const form = h("form", { novalidate: true },
    h("div", { class: "dialogo-cabecera" },
      h("h2", { id: `${prefijo}-titulo`, text: titulo }),
      h("button", { type: "button", class: "boton-icono", "aria-label": "Cerrar", text: "✕", onclick: cerrar })),
    h("div", { class: "dialogo-cuerpo" },
      typeof intro === "string" ? h("p", { class: "ayuda", text: intro }) : intro || null,
      campos.map((c) => bloque(c, prefijo)),
      errorGeneral,
      h("div", { class: "acciones" },
        h("button", { type: "button", class: "boton boton-secundario", text: "Cancelar", onclick: cerrar }),
        boton)));
  dialogo.append(form);
  dialogo.addEventListener("close", () => dialogo.remove());
  document.body.append(dialogo);
  const clave = nuevaClave(); // una por intención: los reintentos no duplican

  form.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    errorGeneral.hidden = true;
    ocupado(boton, true, "Guardando…");
    try {
      await alGuardar(leer(form, campos), clave);
      cerrar();
    } catch (error) {
      mostrarErrores(form, error instanceof ErrorApi || error?.campos ? error : null);
      errorGeneral.textContent = error.message;
      errorGeneral.hidden = false;
    } finally {
      if (dialogo.isConnected) ocupado(boton, false);
    }
  });
  dialogo.showModal();
  form.querySelector("input:not([type=hidden]), select, textarea")?.focus();
  return dialogo;
}

/** Diálogo de solo lectura (detalle de una compra, de un proveedor…). */
export function abrirDetalle(titulo, ...contenido) {
  const prefijo = `det${++contador}`;
  const dialogo = h("dialog", { class: "dialogo", "aria-labelledby": `${prefijo}-titulo` },
    h("div", { class: "dialogo-cabecera" },
      h("h2", { id: `${prefijo}-titulo`, text: titulo }),
      h("button", { type: "button", class: "boton-icono", "aria-label": "Cerrar", text: "✕", onclick: () => dialogo.close() })),
    h("div", { class: "dialogo-cuerpo" }, ...contenido));
  dialogo.addEventListener("close", () => dialogo.remove());
  document.body.append(dialogo);
  dialogo.showModal();
  return dialogo;
}

/** Datos de definición ("Etiqueta: valor") para detalles. */
export function datosDefinicion(pares) {
  return h("dl", { class: "definiciones" }, pares.filter(([, v]) => v !== undefined).flatMap(([k, v]) =>
    [h("dt", { text: k }), h("dd", {}, v ?? "—")]));
}
