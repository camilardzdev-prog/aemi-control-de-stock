// Borrador de una carga a medio hacer (venta, pedido, compra, movimiento) para no perderla si
// vence la sesión. Vive en sessionStorage: solo en esta pestaña y hasta que se cierra.
//
// Guarda lo escrito y los identificadores; los productos, el cliente, los precios de venta y el
// stock se piden de nuevo al recuperarlo. Es de un usuario: si ingresa otro, se borra.
const PREFIJO = "aemicode.borrador.";
const VIGENCIA_MS = 12 * 60 * 60 * 1000;
const usuario = document.getElementById("panel")?.dataset.usuario;
let sesionCerrada = false;

export const guardaBorradores = () => !sesionCerrada;

function claves() {
  try {
    return Object.keys(sessionStorage).filter((k) => k.startsWith(PREFIJO));
  } catch {
    return []; // almacenamiento bloqueado
  }
}

export const hayBorradores = () => claves().length > 0;

export function leerBorrador(nombre) {
  try {
    const guardado = JSON.parse(sessionStorage.getItem(PREFIJO + nombre) || "null");
    if (guardado && guardado.usuario === usuario && Date.now() - guardado.t < VIGENCIA_MS) return guardado;
  } catch {
    // dato corrupto: se descarta
  }
  borrarBorrador(nombre);
  return null;
}

export function guardarBorrador(nombre, datos) {
  if (sesionCerrada || !usuario) return;
  try {
    sessionStorage.setItem(PREFIJO + nombre, JSON.stringify({ ...datos, usuario, t: Date.now() }));
  } catch {
    // almacenamiento lleno o bloqueado: queda el aviso del navegador al salir
  }
}

export function borrarBorrador(nombre) {
  try {
    sessionStorage.removeItem(PREFIJO + nombre);
  } catch {
    // nada que borrar
  }
}

/** Al cerrar sesión a propósito: borra todo y no vuelve a guardar al salir de la página. */
export function olvidarBorradores() {
  sesionCerrada = true;
  for (const k of claves()) sessionStorage.removeItem(k);
}

/** Al abrir cualquier pantalla: lo que dejó otra persona en esta pestaña se borra. */
export function olvidarAjenos() {
  for (const k of claves()) leerBorrador(k.slice(PREFIJO.length));
}

/** Valores de los campos con nombre de un formulario, y su inversa. */
export const leerCampos = (form) => Object.fromEntries([...form.elements].filter((el) => el.name)
  .map((el) => [el.name, el.type === "checkbox" ? el.checked : el.value]));

export function ponerCampos(form, campos) {
  for (const [nombre, valor] of Object.entries(campos || {})) {
    const el = form.elements[nombre];
    if (!el) continue;
    if (el.type === "checkbox") el.checked = valor;
    else el.value = valor;
  }
}
