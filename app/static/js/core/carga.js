// Carga de zonas de la página con estados uniformes (cargando, vacío, error) y cancelación.
//
// - Cada carga nueva cancela la anterior (AbortController): una respuesta vieja que llega
//   tarde nunca pisa a la nueva (por ejemplo al tipear rápido en un filtro).
// - Mientras carga se conserva el contenido anterior atenuado, sin parpadeo. El aviso
//   "Cargando…" aparece solo si la respuesta tarda (y en la primera carga).
// - Si falla, se muestra el error en la misma zona con un botón "Reintentar". Un corte suele
//   voltear varias zonas a la vez: cualquiera de esos botones recupera todas las que fallaron,
//   y no toca las que sí cargaron.
import { esCancelado } from "./api.js";
import { marcarErrores } from "./filtros.js";
import { h } from "./formato.js";

const DEMORA_INDICADOR_MS = 250;

export function estadoCargando(texto = "Cargando…") {
  return h("p", { class: "estado estado-cargando", role: "status", text: texto });
}

const fallidas = new Map(); // zona con error a la vista -> {mensaje, cargar}

function reintentarTodo(e) {
  // El botón desaparece: el foco queda en el contenido y no vuelve al principio de la página.
  e.currentTarget.closest("dialog, main")?.focus({ preventScroll: true });
  for (const { cargar } of [...fallidas.values()]) cargar();
}

function estadoError(mensaje) {
  // El mismo error en varias zonas se anuncia una sola vez al lector de pantalla.
  const anunciado = [...fallidas].some(([zona, falla]) => falla.mensaje === mensaje && zona.getClientRects().length);
  return h("div", { class: "estado estado-error", role: anunciado ? null : "alert" },
    h("p", { class: "campo-error", text: mensaje }),
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Reintentar", onclick: reintentarTodo }));
}

/**
 * Un mismo pedido para varias zonas. Si falla se olvida, así "Reintentar" vuelve a pedirlo.
 * @param {(signal: AbortSignal) => Promise<object>} pedir
 */
export function compartir(pedir) {
  let pedido = null;
  return (signal) => (pedido ??= pedir(signal).catch((error) => { pedido = null; throw error; }));
}

/**
 * @param {HTMLElement} zona  contenedor que se reemplaza con el resultado
 * @param {{filtros?: HTMLFormElement, discreta?: boolean}} opciones
 *   filtros: formulario donde señalar los que rechace el servidor; discreta: sin "Cargando…"
 * @returns {(tarea: (signal: AbortSignal) => Promise<Node|Node[]>) => Promise<boolean>}
 *   Ejecuta la tarea y dibuja lo que devuelve. Resuelve true si dibujó, false si fue
 *   reemplazada por una carga más nueva o falló (el error ya quedó a la vista).
 */
export function cargador(zona, { filtros, discreta = false } = {}) {
  let actual = null;

  return async function cargar(tarea) {
    actual?.abort();
    const controlador = new AbortController();
    actual = controlador;
    const vigente = () => actual === controlador;
    fallidas.delete(zona);

    zona.setAttribute("aria-busy", "true");
    const primeraVez = !zona.hasChildNodes() || zona.querySelector(":scope > .estado");
    const indicador = setTimeout(() => {
      if (!vigente() || discreta) return;
      if (primeraVez) zona.replaceChildren(estadoCargando());
      else zona.classList.add("cargando");
    }, primeraVez ? 0 : DEMORA_INDICADOR_MS);

    try {
      const resultado = await tarea(controlador.signal);
      if (!vigente()) return false;
      if (filtros) marcarErrores(filtros);
      zona.replaceChildren(...[resultado].flat().filter(Boolean));
      return true;
    } catch (error) {
      if (esCancelado(error) || !vigente()) return false;
      if (filtros) marcarErrores(filtros, error.campos);
      for (const otra of fallidas.keys()) if (!otra.isConnected) fallidas.delete(otra); // diálogos cerrados
      zona.replaceChildren(estadoError(error.message));
      fallidas.set(zona, { mensaje: error.message, cargar: () => cargar(tarea) });
      return false;
    } finally {
      clearTimeout(indicador);
      if (vigente()) {
        zona.classList.remove("cargando");
        zona.setAttribute("aria-busy", "false");
      }
    }
  };
}

/** Carga que no dibuja nada propio: su zona solo aparece si falla. */
function cargarAparte(ubicar, tarea) {
  const zona = h("div", { class: "zona-aparte" });
  ubicar(zona);
  return cargador(zona, { discreta: true })(async (signal) => { await tarea(signal); return []; });
}

/** Agrega a un select las opciones que devuelve obtener: [[valor, texto], ...]. */
export function cargarOpciones(select, obtener) {
  return cargarAparte((zona) => select.closest(".campo").append(zona), async (signal) => {
    select.append(...(await obtener(signal)).map(([value, text]) => h("option", { value, text })));
  });
}

/**
 * Completa los formularios de una tarjeta con lo que hay guardado. Hasta que llega no se pueden
 * usar: enviarlos vacíos pisaría los datos reales.
 */
export function cargarFormularios(forms, completar) {
  forms.forEach((form) => { form.inert = true; });
  return cargarAparte((zona) => forms[0].closest(".tarjeta").querySelector(".tarjeta-titulo").after(zona), async (signal) => {
    await completar(signal);
    forms.forEach((form) => { form.inert = false; });
  });
}
