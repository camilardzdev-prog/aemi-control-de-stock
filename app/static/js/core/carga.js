// Carga de zonas de la página con estados uniformes (cargando, vacío, error) y cancelación.
//
// - Cada carga nueva cancela la anterior (AbortController): una respuesta vieja que llega
//   tarde nunca pisa a la nueva (por ejemplo al tipear rápido en un filtro).
// - Mientras carga se conserva el contenido anterior atenuado, sin parpadeo. El aviso
//   "Cargando…" aparece solo si la respuesta tarda (y en la primera carga).
// - Si falla, se muestra el error en la misma zona con un botón "Reintentar".
import { esCancelado } from "./api.js";
import { marcarErrores } from "./filtros.js";
import { h } from "./formato.js";

const DEMORA_INDICADOR_MS = 250;

export function estadoCargando(texto = "Cargando…") {
  return h("p", { class: "estado estado-cargando", role: "status", text: texto });
}

export function estadoError(mensaje, alReintentar) {
  return h("div", { class: "estado estado-error", role: "alert" },
    h("p", { class: "campo-error", text: mensaje }),
    alReintentar ? h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Reintentar", onclick: alReintentar }) : null);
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
 * @param {{filtros?: HTMLFormElement}} opciones  formulario donde señalar los filtros rechazados
 * @returns {(tarea: (signal: AbortSignal) => Promise<Node|Node[]>) => Promise<boolean>}
 *   Ejecuta la tarea y dibuja lo que devuelve. Resuelve true si dibujó, false si fue
 *   reemplazada por una carga más nueva o falló (el error ya quedó a la vista).
 */
export function cargador(zona, { filtros } = {}) {
  let actual = null;

  return async function cargar(tarea) {
    actual?.abort();
    const controlador = new AbortController();
    actual = controlador;
    const vigente = () => actual === controlador;

    zona.setAttribute("aria-busy", "true");
    const primeraVez = !zona.hasChildNodes() || zona.querySelector(":scope > .estado");
    const indicador = setTimeout(() => {
      if (!vigente()) return;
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
      zona.replaceChildren(estadoError(error.message, () => cargar(tarea)));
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
