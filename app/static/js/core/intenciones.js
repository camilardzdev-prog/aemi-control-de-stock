// Una clave de idempotencia por INTENCIÓN (vender este carrito, anular esta venta), no por
// clic: se conserva en cada reintento hasta que el servidor confirma. Así, si la respuesta
// se perdió, reintentar devuelve lo que ya quedó registrado en vez de repetirlo.
//
// La clave no se renueva ante un error de negocio (sin stock, cambió el total): el servidor
// solo la guarda si la operación se registró, y renovarla con una solicitud anterior todavía
// en curso podría duplicarla.
import { ErrorApi, nuevaClave, sesionVencida } from "./api.js";
import { borrarBorrador, guardaBorradores, guardarBorrador, leerBorrador } from "./borrador.js";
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
 *   estaba registrada y no deja confirmar hasta que la persona decida qué hacer con la carga;
 * - al salir de la página deja un borrador (core/borrador.js), que recuperar() vuelve a cargar.
 *
 * @param {{form: HTMLFormElement, bloque: HTMLElement, boton: HTMLButtonElement,
 *          cajaError: HTMLElement, describir: (data: object) => string, vaciar: () => void, hayCarga: () => boolean,
 *          alRegistrar: (data: object|null) => void, alError?: (error: Error) => void,
 *          traducir?: (error: Error) => string|null, alCambiar?: () => void, texto?: string,
 *          borrador: {nombre: string, revisar: string, leer: () => object, poner: (datos: object) => Promise<string[]>}}} o
 *   alRegistrar recibe null cuando la operación era de un intento anterior y ya se informó.
 */
export function crearEnvio({ form, bloque, boton, cajaError, describir, vaciar, hayCarga, alRegistrar,
  alError = () => {}, traducir = () => null, alCambiar = () => {}, texto = "Registrando…", borrador }) {
  let clave = nuevaClave();
  let enviando = false;
  let porResolver = false;
  let pudoLlegar = false; // se envió con esta clave y no se sabe si quedó registrada
  let recuperando = false;
  const avisoBorrador = h("div", { class: "alerta alerta-aviso", role: "status", hidden: true });
  bloque.before(avisoBorrador);

  // Cerrar la pestaña borra también el borrador: por eso se avisa igual.
  addEventListener("beforeunload", (e) => {
    if (hayCarga() && !sesionVencida() && guardaBorradores()) e.preventDefault();
  });

  function conservar() {
    if (recuperando) return;
    if (hayCarga()) guardarBorrador(borrador.nombre, { ...borrador.leer(), clave: pudoLlegar ? clave : null });
    else borrarBorrador(borrador.nombre);
  }
  addEventListener("pagehide", conservar);
  // En el celular, una pestaña en segundo plano se puede cerrar sin pasar por pagehide.
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") conservar(); });

  function renovar() {
    clave = nuevaClave();
    pudoLlegar = false;
  }

  function terminarCarga() {
    renovar();
    vaciar();
    borrarBorrador(borrador.nombre);
    avisoBorrador.hidden = true;
  }

  /** Vuelve a cargar lo que quedó a medias en esta pestaña, si es de este usuario. */
  async function recuperar() {
    const guardado = leerBorrador(borrador.nombre);
    if (!guardado) return;
    const boton = (textoBoton, onclick) => h("button", { type: "button", class: "boton boton-secundario boton-chico", text: textoBoton, onclick });
    const descartar = boton("Descartar", () => {
      recuperando = false;
      bloque.inert = false;
      terminarCarga();
      alCambiar();
    });
    const mostrar = (mensaje, ...botones) => {
      avisoBorrador.replaceChildren(h("span", { text: mensaje }), h("span", { class: "acciones" }, ...botones));
      avisoBorrador.hidden = false;
    };
    recuperando = true;
    bloque.inert = true;
    try {
      const faltantes = await borrador.poner(guardado);
      if (guardado.clave) {
        clave = guardado.clave;
        pudoLlegar = true;
      }
      recuperando = false;
      bloque.inert = false;
      mostrar(["Recuperamos lo que estabas cargando.", ...faltantes, pudoLlegar
        ? "No sabemos si llegó a registrarse: confirmalo de nuevo. Si ya estaba registrado, no se repite."
        : borrador.revisar].join(" "), descartar);
      alCambiar();
    } catch (error) {
      mostrar(`No se pudo recuperar lo que estabas cargando: ${error.message}`, boton("Reintentar", recuperar), descartar);
    }
  }

  function mostrarRecuperada(data) {
    porResolver = true;
    const resolver = (limpiar) => () => {
      porResolver = false;
      renovar();
      cajaError.hidden = true;
      cajaError.replaceChildren();
      if (limpiar) terminarCarga();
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
    const pudoAntes = pudoLlegar;
    pudoLlegar = true;
    cajaError.hidden = true;
    bloque.inert = true;
    ocupado(boton, true, texto);
    try {
      const { data, repetida } = await peticion(clave);
      terminarCarga();
      if (repetida) aviso(`${describir(data)} ya había quedado registrada en el intento anterior: no se repitió.`, "exito", 8000);
      alRegistrar(repetida ? null : data);
    } catch (error) {
      // Rechazada antes de llegar a la operación, no dice nada sobre el intento anterior.
      const sinEvaluar = [401, 403, 429].includes(error.status) || error.code === "csrf_invalido";
      const registrada = yaRegistrada(error);
      if (!esIncierto(error)) pudoLlegar = Boolean(registrada) || (sinEvaluar && pudoAntes);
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

  return { enviar, recuperar, enviando: () => enviando, bloqueado: () => enviando || porResolver };
}
