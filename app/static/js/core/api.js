// Cliente de la API: CSRF, idempotencia, manejo uniforme de errores y sesión vencida.

const metaCsrf = () => document.querySelector('meta[name="csrf-token"]');

export class ErrorApi extends Error {
  constructor(status, error) {
    super(error?.message || "No se pudo completar la operación.");
    this.status = status;
    this.code = error?.code || "error_desconocido";
    this.details = error?.details || null;
    this.requestId = error?.request_id || null;
  }

  // Errores por campo: { campo: ["mensaje", ...] }
  get campos() {
    return this.details?.campos || {};
  }
}

let vencida = false;
/** true si ya se está yendo a la pantalla de ingreso porque venció la sesión. */
export const sesionVencida = () => vencida;

function irAIngresar() {
  vencida = true;
  location.assign(`/login?siguiente=${encodeURIComponent(location.pathname + location.search)}`);
}

// Sin sesión, el servidor rechaza primero el token del formulario y no responde 401.
async function comprobarSesion(error) {
  if (error?.code !== "csrf_invalido") return;
  const r = await fetch("/api/v1/auth/sesion", { credentials: "same-origin" }).catch(() => null);
  if (r?.status === 401) irAIngresar();
}

export function actualizarCsrf(token) {
  if (token && metaCsrf()) metaCsrf().content = token;
}

// UUID v4 con crypto.getRandomValues: funciona también por http en la red local
// (crypto.randomUUID exige contexto seguro).
export function nuevaClave() {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/**
 * @param {string} metodo  GET | POST | PATCH | DELETE
 * @param {string} ruta    p. ej. "/api/v1/usuarios"
 * @param {{cuerpo?: object, clave?: string, redirigirSiNoAutenticado?: boolean, signal?: AbortSignal}} opciones
 *   clave: Idempotency-Key. Generala UNA vez por intención (al abrir el formulario) y
 *   reutilizala en los reintentos.
 *   signal: permite cancelar una consulta que quedó vieja (ver core/carga.js); la
 *   cancelación se informa como ErrorApi con code "cancelado".
 */
export async function api(metodo, ruta, { cuerpo, clave, redirigirSiNoAutenticado = true, signal } = {}) {
  const headers = { Accept: "application/json" };
  if (cuerpo !== undefined) headers["Content-Type"] = "application/json";
  if (metodo !== "GET") headers["X-CSRFToken"] = metaCsrf()?.content || "";
  if (clave) headers["Idempotency-Key"] = clave;

  let respuesta;
  try {
    respuesta = await fetch(ruta, {
      method: metodo,
      headers,
      body: cuerpo !== undefined ? JSON.stringify(cuerpo) : undefined,
      credentials: "same-origin",
      signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") throw new ErrorApi(0, { code: "cancelado", message: "Consulta cancelada." });
    throw new ErrorApi(0, { code: "sin_conexion", message: "No hay conexión con el servidor." });
  }

  let datos;
  try {
    datos = await respuesta.json();
  } catch (error) {
    if (error?.name === "AbortError") throw new ErrorApi(0, { code: "cancelado", message: "Consulta cancelada." });
    // Una respuesta exitosa cortada a la mitad es una respuesta perdida, no un éxito vacío.
    if (respuesta.ok) throw new ErrorApi(0, { code: "sin_conexion", message: "La respuesta del servidor llegó incompleta." });
    datos = null;
  }

  if (redirigirSiNoAutenticado) {
    if (respuesta.status === 401) irAIngresar();
    await comprobarSesion(datos?.error);
  }
  if (!respuesta.ok) throw new ErrorApi(respuesta.status, datos?.error);
  if (datos?.csrf_token) actualizarCsrf(datos.csrf_token);
  // La operación ya estaba registrada de un intento anterior: se devolvió, no se repitió.
  if (datos && respuesta.headers?.get("Idempotent-Replayed") === "true") datos.repetida = true;
  return datos;
}

/** true si el error es solo la cancelación de una consulta reemplazada por otra más nueva. */
export const esCancelado = (error) => error instanceof ErrorApi && error.code === "cancelado";

/**
 * Envía un formulario con archivos (multipart/form-data): imágenes e importaciones.
 * Mismo manejo de CSRF, errores y sesión vencida que api().
 * @param {string} ruta
 * @param {FormData} datos
 */
export async function subir(ruta, datos, { signal } = {}) {
  let respuesta;
  try {
    respuesta = await fetch(ruta, {
      method: "POST",
      headers: { Accept: "application/json", "X-CSRFToken": metaCsrf()?.content || "" },
      body: datos, // el navegador arma el multipart con su "boundary"
      credentials: "same-origin",
      signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") throw new ErrorApi(0, { code: "cancelado", message: "Consulta cancelada." });
    throw new ErrorApi(0, { code: "sin_conexion", message: "No hay conexión con el servidor." });
  }
  let cuerpo;
  try {
    cuerpo = await respuesta.json();
  } catch {
    cuerpo = null;
  }
  if (respuesta.status === 401) irAIngresar();
  await comprobarSesion(cuerpo?.error);
  if (!respuesta.ok) throw new ErrorApi(respuesta.status, cuerpo?.error);
  return cuerpo;
}
