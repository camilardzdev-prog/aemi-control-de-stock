// Importes exactos en el navegador: centavos enteros (BigInt) a partir del TEXTO.
// Nunca se usa aritmética de punto flotante para dinero (0.1 + 0.2 !== 0.3).
// El total que se muestra es una estimación; el servidor recalcula y valida.

const PATRON = /^(-)?(\d{1,15})(?:[.,](\d{0,2}))?$/;
const CON_MILES = /^-?\d{1,3}(?:(?:\.\d{3})+,|(?:,\d{3})+\.)\d{0,2}$/; // grupos de a tres

// Mismo tope que el servidor (app/precision.py, columnas DECIMAL(14,2)): 999.999.999.999,99.
export const IMPORTE_MAXIMO_CENTAVOS = 99999999999999n;
export const MENSAJE_MAXIMO = "Supera el importe máximo permitido ($ 999.999.999.999,99).";

/** true si el importe (en centavos) pasa el máximo que acepta el sistema. */
export const excedeMaximo = (centavos) => centavos !== null && centavos > IMPORTE_MAXIMO_CENTAVOS;

/**
 * Valida un importe escrito por el usuario. Devuelve null si es válido o el mensaje a
 * mostrar: formato inválido, negativo (salvo `permitirNegativo`) o mayor al máximo.
 */
export function errorImporte(texto, { obligatorio = false, permitirNegativo = false } = {}) {
  const limpio = String(texto ?? "").trim();
  if (limpio === "") return obligatorio ? "Obligatorio." : null;
  const centavos = aCentavos(limpio);
  if (centavos === null) {
    return /^\d{1,3}(\.\d{3})+$/.test(limpio)
      ? `Importe inválido: escribí ${limpio.replaceAll(".", "")}, sin el punto de los miles.`
      : "Importe inválido: usá hasta 2 decimales (ej. 1500,50).";
  }
  if (!permitirNegativo && centavos < 0n) return "No puede ser negativo.";
  if (excedeMaximo(centavos)) return MENSAJE_MAXIMO;
  return null;
}

const CANTIDAD_MAXIMA = 1_000_000_000; // MAX_STOCK en app/schemas/catalogo.py

/**
 * Valida una cantidad de unidades escrita por el usuario: null si es válida o el mensaje a
 * mostrar. Nunca se corrige sola: "0", "-2" o "2,5" no son una cantidad que alguien quiso cargar.
 */
export function errorCantidad(texto, { minimo = 1 } = {}) {
  const limpio = String(texto ?? "").trim();
  if (limpio === "") return "Escribí la cantidad.";
  if (/^\d+$/.test(limpio)) {
    if (Number(limpio) < minimo) return `Tiene que ser ${minimo} o más.`;
    return Number(limpio) > CANTIDAD_MAXIMA ? "Es demasiado grande." : null;
  }
  if (/^-\s*\d/.test(limpio)) return "No puede ser negativa.";
  if (/^\d{1,3}(\.\d{3})+$/.test(limpio)) return `Escribí ${limpio.replaceAll(".", "")}, sin el punto de los miles.`;
  return /^\d*[.,]\d*$/.test(limpio) ? "Tiene que ser un número entero, sin decimales." : "Tiene que ser un número entero.";
}

/** "1.500,50" / "1500.50" / "1500,5" / "1500" -> 150050n. Devuelve null si es inválido. */
export function aCentavos(texto) {
  if (texto === null || texto === undefined) return null;
  let limpio = String(texto).trim().replace(/\s/g, "");
  if (limpio === "") return 0n;
  // Si hay punto y coma, el último separador es el decimal ("1.500,50" o "1,500.50").
  if (limpio.includes(".") && limpio.includes(",")) {
    if (!CON_MILES.test(limpio)) return null;
    const miles = limpio.lastIndexOf(",") > limpio.lastIndexOf(".") ? "." : ",";
    limpio = limpio.replaceAll(miles, "");
  }
  const m = PATRON.exec(limpio);
  if (!m) return null;
  const [, signo, enteros, decimales = ""] = m;
  const centavos = BigInt(enteros) * 100n + BigInt((decimales + "00").slice(0, 2));
  return signo ? -centavos : centavos;
}

/** Centavos -> texto decimal exacto con punto: 150050n -> "1500.50". */
export function aTexto(centavos) {
  const negativo = centavos < 0n;
  const abs = negativo ? -centavos : centavos;
  const texto = `${abs / 100n}.${String(abs % 100n).padStart(2, "0")}`;
  return negativo ? `-${texto}` : texto;
}

/** Importe de línea: precio (texto) × cantidad (entero). */
export function lineaCentavos(precioTexto, cantidad) {
  const precio = aCentavos(precioTexto);
  if (precio === null || !Number.isInteger(cantidad) || cantidad < 0) return null;
  return precio * BigInt(cantidad);
}

export function sumarCentavos(valores) {
  return valores.reduce((total, v) => total + v, 0n);
}
