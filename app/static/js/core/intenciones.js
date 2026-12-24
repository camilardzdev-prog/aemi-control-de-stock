// Una clave de idempotencia por INTENCIÓN (vender este carrito, anular esta venta), no por
// clic: se conserva en cada reintento hasta que el servidor confirma. Así, si la respuesta
// se perdió, reintentar devuelve lo que ya quedó registrado en vez de repetirlo.
//
// La clave no se renueva ante un error de negocio (sin stock, cambió el total): el servidor
// solo la guarda si la operación se registró, y renovarla con una solicitud anterior todavía
// en curso podría duplicarla.
import { ErrorApi, nuevaClave } from "./api.js";
import { h, mostrarErrores } from "./formato.js";
import { aviso, ocupado } from "./ui.js";

const claves = new Map();

/** Clave vigente de una intención, p. ej. "anular-venta:15". */
export function claveDe(intencion) {
  if (!claves.has(intencion)) claves.set(intencion, nuevaClave());
  return claves.get(intencion);
}

export function cerrarIntencion(intencion) {
  claves.delete(intencion);
}

/** Ejecuta fn(clave) y da por cerrada la intención solo si terminó bien. */
export async function conIntencion(intencion, fn) {
  const resultado = await fn(claveDe(intencion));
  cerrarIntencion(intencion);
  return resultado;
}

/** true si no se sabe si el servidor llegó a registrar la operación. */
export const esIncierto = (error) => error instanceof ErrorApi && (error.code === "sin_conexion" || error.status >= 500);

export function mensajeDeError(error) {
  return esIncierto(error) && error.code !== "datos_ocupados"
    ? `${error.message} No sabemos si la operación llegó a registrarse: reintentá desde acá. Si ya estaba registrada, no se repite.`
    : error.message;
}

/** Operación que ya había quedado registrada con esta clave y otros datos (o null). */
export const yaRegistrada = (error) => (error?.code === "clave_idempotencia_reutilizada" ? error.details?.registrada ?? null : null);

/**
 * Envío de un formulario con ítems cargados (venta, pedido, compra, movimiento):
 * - un solo envío a la vez, con el bloque inerte: lo que se envía es lo que se ve;
 * - si falla, se conserva todo lo cargado y la misma clave;
 * - si una respuesta se perdió y los datos se editaron después, muestra la operación que ya
 *   estaba registrada y no deja confirmar hasta que la persona decida qué hacer con la carga.
 *
 * @param {{form: HTMLFormElement, bloque: HTMLElement, boton: HTMLButtonElement,
 *          cajaError: HTMLElement, describir: (data: object) => string, vaciar: () => void, hayCarga: () => boolean,
 *          alRegistrar: (data: object|null) => void, alError?: (error: Error) => void,
 *          traducir?: (error: Error) => string|null, alCambiar?: () => void, texto?: string}} o
 *   alRegistrar recibe null cuando la operación era de un intento anterior y ya se informó.
 */
export function crearEnvio({ form, bloque, boton, cajaError, describir, vaciar, hayCarga, alRegistrar,
  alError = () => {}, traducir = () => null, alCambiar = () => {}, texto = "Registrando…" }) {
  let clave = nuevaClave();
  let enviando = false;
  let porResolver = false;

  // Recargar, volver atrás o que venza la sesión borraría lo cargado.
  addEventListener("beforeunload", (e) => { if (hayCarga()) e.preventDefault(); });

  function mostrarRecuperada(data) {
    porResolver = true;
    const resolver = (limpiar) => () => {
      porResolver = false;
      clave = nuevaClave();
      cajaError.hidden = true;
      cajaError.replaceChildren();
      if (limpiar) vaciar();
      alCambiar();
    };
    cajaError.replaceChildren(
      h("strong", { text: `${describir(data)} ya había quedado registrada en un intento anterior.` }),
      " Lo que está cargado ahora tiene cambios y NO se registró. ¿Qué querés hacer?",
      h("span", { class: "acciones" },
        h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Vaciar la carga", onclick: resolver(true) }),
        h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Conservarla como operación nueva", onclick: resolver(false) })));
    cajaError.hidden = false;
  }

  /** Lleva a lo que hay que corregir: el primer campo rechazado o, si no hay, el mensaje. */
  function mostrarFalla() {
    const rechazado = form.querySelector(".campo-error[data-error]:not([hidden])")?.closest(".campo")?.querySelector("input, select, textarea");
    if (rechazado) rechazado.focus();
    else if (!cajaError.hidden) cajaError.scrollIntoView({ block: "nearest" });
  }

  async function enviar(peticion) {
    if (enviando || porResolver) return;
    enviando = true;
    cajaError.hidden = true;
    bloque.inert = true;
    ocupado(boton, true, texto);
    try {
      const { data, repetida } = await peticion(clave);
      clave = nuevaClave();
      vaciar();
      if (repetida) aviso(`${describir(data)} ya había quedado registrada en el intento anterior: no se repitió.`, "exito", 8000);
      alRegistrar(repetida ? null : data);
    } catch (error) {
      const registrada = yaRegistrada(error);
      if (registrada) {
        mostrarRecuperada(registrada);
        alRegistrar(null);
      } else {
        if (error instanceof ErrorApi) mostrarErrores(form, error);
        cajaError.textContent = traducir(error) || mensajeDeError(error);
        cajaError.hidden = false;
        alError(error);
      }
    } finally {
      enviando = false;
      bloque.inert = false;
      ocupado(boton, false);
      alCambiar();
      mostrarFalla();
    }
  }

  return { enviar, enviando: () => enviando, bloqueado: () => enviando || porResolver };
}
