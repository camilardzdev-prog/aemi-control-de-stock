// Cotización del servidor para un carrito (Ventas y Pedidos). El precio lo decide siempre el
// servidor; acá se garantiza que solo se pueda confirmar un importe vigente:
// - cualquier cambio la invalida EN EL MOMENTO (no cuando sale la consulta, 250 ms después);
// - una respuesta vieja que llega tarde se descarta;
// - si falla, queda el error a la vista y se puede reintentar.
import { api, esCancelado } from "./api.js";
import { conCantidadInvalida, itemDe } from "./mayorista.js";
import { esperar } from "./ui.js";

const PENDIENTE = Object.freeze({ subtotal: null, vigente: false, error: null });

/**
 * @param {{items: Map<number, object>, cliente: () => object|null,
 *          alLinea: (fila: object) => void, alCambiar: () => void}} opciones
 *   alLinea: cambiaron los datos de la fila (precio, subtotal, origen, escala, disponible) o su
 *   subtotal dejó de estar vigente; alCambiar: cambió el estado.
 */
export function crearCotizador({ items, cliente, alLinea, alCambiar }) {
  let estado = PENDIENTE;
  let enCurso = null;

  async function consultar() {
    descartar();
    alCambiar();
    if (!items.size || conCantidadInvalida(items)) return;
    const controlador = new AbortController();
    enCurso = controlador;
    try {
      const { data } = await api("POST", "/api/v1/ventas/cotizar", {
        cuerpo: { items: [...items.values()].map(itemDe), cliente_id: cliente()?.id ?? null },
        signal: controlador.signal,
      });
      if (enCurso !== controlador) return;
      for (const linea of data.items) {
        const fila = items.get(linea.variante_id);
        if (!fila) continue;
        Object.assign(fila, { precio: linea.precio_unitario, subtotal: linea.subtotal, origen: linea.origen_precio, escala: linea.escala_desde, disponible: linea.disponible });
        alLinea(fila);
      }
      estado = { subtotal: data.subtotal, vigente: true, error: null };
    } catch (error) {
      if (esCancelado(error) || enCurso !== controlador) return;
      estado = { subtotal: null, vigente: false, error: error.message };
    }
    alCambiar();
  }
  const programar = esperar(consultar, 250);

  function descartar() {
    programar.cancelar();
    enCurso?.abort();
    enCurso = null;
    estado = PENDIENTE;
  }

  return {
    estado: () => estado,
    descartar,
    ahora: consultar,
    invalidar() {
      descartar();
      for (const fila of items.values()) {
        fila.subtotal = null;
        alLinea(fila);
      }
      alCambiar();
      if (items.size && !conCantidadInvalida(items)) programar();
    },
  };
}
