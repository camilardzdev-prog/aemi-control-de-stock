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
 * @param {{cuerpo?: object, clave?: string, redirigirSiNoAutenticado?: boolean}} opciones
 *   clave: Idempotency-Key. Generala UNA vez por intención (al abrir el formulario) y
 *   reutilizala en los reintentos.
 */
export async function api(metodo, ruta, { cuerpo, clave, redirigirSiNoAutenticado = true } = {}) {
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
    });
  } catch {
    throw new ErrorApi(0, { code: "sin_conexion", message: "No hay conexión con el servidor." });
  }

  let datos = null;
  try {
    datos = await respuesta.json();
  } catch {
    datos = null;
  }

  if (respuesta.status === 401 && redirigirSiNoAutenticado) {
    const siguiente = encodeURIComponent(location.pathname + location.search);
    location.assign(`/login?siguiente=${siguiente}`);
  }
  if (!respuesta.ok) throw new ErrorApi(respuesta.status, datos?.error);
  if (datos?.csrf_token) actualizarCsrf(datos.csrf_token);
  return datos;
}
