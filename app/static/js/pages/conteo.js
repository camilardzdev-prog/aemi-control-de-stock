// Conteo físico: se carga lo que hay en el estante y el stock se ajusta por la diferencia.
//
// Cada fila recuerda el stock que tenía el producto al agregarlo ("visto"). Si al confirmar es
// otro, hubo movimientos durante el conteo: el servidor no ajusta nada y esa fila se cuenta de nuevo.
import { api } from "../core/api.js";
import { h, numero, puede, tabla, tablaViva } from "../core/formato.js";
import { crearEnvio } from "../core/intenciones.js";
import { avisarReservas, borradorDeCarga, campoCantidad, celdaProducto, conCantidadInvalida } from "../core/mayorista.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso } from "../core/ui.js";

const MAXIMO = 200; // MAX_ITEMS_LOTE en app/services/stock.py
const SIN_CONTAR = "Escribí la cantidad.";

const items = new Map();
const form = document.getElementById("form-conteo");
const resumen = document.getElementById("resumen");
const resultado = document.getElementById("resultado");

const conSigno = (n) => (n > 0 ? "+" : n < 0 ? "−" : "") + numero(Math.abs(n));
const contada = (f) => f.cantidad !== null && !f.errorCantidad;
const textoDiferencia = (f) => (!contada(f) ? "—" : f.cantidad === f.visto ? "Coincide" : conSigno(f.cantidad - f.visto));

function celdaContado(f) {
  const { entrada, error } = campoCantidad(f, f.producto.nombre, { valor: f.cantidad ?? "", minimo: 0,
    alEscribir: (n) => { f.cantidad = n; f.cambio = null; }, alCambiar: () => {
      f.diferencia.textContent = textoDiferencia(f);
      actualizar();
    } });
  // Enter vuelve al buscador, para seguir con el próximo producto.
  entrada.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); selector.foco(); } });
  return h("div", {}, entrada, error);
}

const vista = tablaViva(document.getElementById("items"), [
  { titulo: "Producto", celda: (f) => h("div", {}, celdaProducto(f), f.cambio ? h("p", { class: "campo-error", text: f.cambio }) : null) },
  { titulo: "Sistema", celda: (f) => numero(f.visto), numero: true },
  { titulo: "Contado", celda: celdaContado, numero: true },
  { titulo: "Diferencia", celda: (f) => { f.diferencia = h("strong", { text: textoDiferencia(f) }); return f.diferencia; }, numero: true },
  { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", text: "✕", "aria-label": `Quitar ${f.producto.nombre}`,
    onclick: () => { items.delete(f.variante.id); vista.quitar(f.variante.id); actualizar(); } }) },
], { clave: (f) => f.variante.id, vacio: "Buscá o escaneá el primer producto para empezar." });

function diferencias() {
  const filas = [...items.values()].filter((f) => contada(f) && f.cantidad !== f.visto).map((f) => f.cantidad - f.visto);
  const sumar = (lista) => lista.reduce((a, b) => a + b, 0);
  return { productos: filas.length, sobran: sumar(filas.filter((d) => d > 0)), faltan: sumar(filas.filter((d) => d < 0)) };
}

const unidades = ({ sobran, faltan }) => [sobran ? conSigno(sobran) : null, faltan ? conSigno(faltan) : null].filter(Boolean).join(" y ");

function actualizar() {
  document.getElementById("confirmar").disabled = envio.bloqueado() || items.size === 0;
  const contados = [...items.values()].filter(contada).length;
  const d = diferencias();
  resumen.textContent = !items.size ? "" : [`Contados: ${contados} de ${items.size}`,
    d.productos ? `con diferencia: ${d.productos} (${unidades(d)} unidades)` : "sin diferencias"].join(" · ");
}

/** El stock se movió desde que se agregó: lo contado ya no sirve para comparar. */
function volverAContar(f, stock) {
  f.cambio = `El stock pasó de ${numero(f.visto)} a ${numero(stock)} mientras contabas: contalo de nuevo.`;
  Object.assign(f, { visto: stock, cantidad: null, escrito: null, errorCantidad: SIN_CONTAR });
  vista.poner(f);
}

const envio = crearEnvio({
  form,
  bloque: document.getElementById("bloque-conteo"),
  boton: document.getElementById("confirmar"),
  cajaError: document.getElementById("error-conteo"),
  describir: (data) => `La carga anterior (${data.items.length} producto/s)`,
  hayCarga: () => items.size > 0,
  vaciar: () => { items.clear(); vista.vaciar(); form.motivo.value = ""; document.getElementById("ultimo").textContent = ""; },
  alRegistrar: (data) => { if (data) mostrarResultado(data); avisarReservas(data); },
  alError: (error) => {
    if (error.code !== "stock_cambio") return;
    for (const { variante_id: id, stock } of error.details.items) volverAContar(items.get(id), stock);
  },
  traducir: (error) => (error.code === "stock_cambio"
    ? "Hubo movimientos mientras contabas y no se ajustó ningún producto. Volvé a contar los marcados y confirmá."
    : null),
  alCambiar: () => actualizar(),
  borrador: borradorDeCarga({ nombre: "conteo", items, form, vista: () => vista, extra: ["visto"],
    revisar: "Revisalo antes de confirmar.", alPoner: (guardado) => {
      for (const f of items.values()) {
        // Con un envío pendiente no se toca: el cambio puede ser de este mismo conteo.
        if (!guardado.clave && f.visto !== f.variante.stock_actual) volverAContar(f, f.variante.stock_actual);
        else if (f.cantidad === null && !f.errorCantidad) f.errorCantidad = SIN_CONTAR;
      }
      actualizar();
    } }),
});

function mostrarResultado(data) {
  const distintos = data.items.filter((i) => i.diferencia);
  const contados = data.items.length === 1 ? "Se contó 1 producto" : `Se contaron ${data.items.length} productos`;
  resultado.replaceChildren(
    h("div", { class: "tarjeta-titulo" }, h("h2", { id: "t-resultado", tabindex: "-1", text: "Conteo registrado" })),
    h("p", { text: distintos.length ? `${contados} y se ajustó el stock de ${distintos.length}.` : `${contados} y todo coincide: no se ajustó nada.` }),
    ...(distintos.length ? [tabla([
      { titulo: "SKU", celda: (i) => i.sku },
      { titulo: "Stock", celda: (i) => `${numero(i.stock_anterior)} → ${numero(i.cantidad_contada)}`, numero: true },
      { titulo: "Diferencia", celda: (i) => conSigno(i.diferencia), numero: true },
    ], distintos)] : []),
    ...(distintos.length && puede("movimientos.ver") ? [h("p", {}, h("a", { href: "/movimientos", text: "Ver en Movimientos" }))] : []));
  resultado.hidden = false;
  document.getElementById("t-resultado").focus();
}

function agregar(variante, producto, { escaneado = false } = {}) {
  if (envio.enviando()) return null;
  let fila = items.get(variante.id);
  if (!fila) {
    if (items.size >= MAXIMO) {
      aviso(`Se cuentan hasta ${MAXIMO} productos por vez: confirmá estos y seguí con otro conteo.`, "error");
      return null;
    }
    fila = { variante, producto, visto: variante.stock_actual, cantidad: null, presentacion: null, cantidadPresentacion: null, errorCantidad: SIN_CONTAR };
    items.set(variante.id, fila);
    resultado.hidden = true;
  }
  if (escaneado) {
    if (fila.escrito) {
      aviso(`Corregí la cantidad de ${producto.nombre} antes de sumar más.`, "error");
      return null;
    }
    const suma = variante.presentacion_escaneada?.factor ?? 1; // el código de un bulto suma sus unidades
    Object.assign(fila, { cantidad: (fila.cantidad ?? 0) + suma, escrito: null, errorCantidad: null, cambio: null });
    document.getElementById("ultimo").textContent = `${producto.nombre} (${variante.sku}): ${numero(fila.cantidad)} contadas.`;
  }
  vista.poner(fila);
  actualizar();
  return escaneado ? null : document.getElementById(`cantidad-${variante.id}`);
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  if (envio.bloqueado() || !items.size) return;
  const falta = conCantidadInvalida(items);
  if (falta) {
    falta.escrito ??= "";
    vista.poner(falta);
    document.getElementById(`cantidad-${falta.variante.id}`).focus();
    return;
  }
  const d = diferencias();
  if (!confirm(d.productos
    ? `Se va a ajustar el stock de ${d.productos === 1 ? "1 producto" : `${d.productos} productos`}: ${unidades(d)} unidades. ¿Confirmar el conteo?`
    : "Todo coincide: no se ajusta nada y queda registrado que se contó. ¿Confirmar el conteo?")) return;
  const cuerpo = { motivo: form.motivo.value.trim(), items: [...items.values()].map((f) => ({ variante_id: f.variante.id, cantidad_contada: f.cantidad, stock_visto: f.visto })) };
  envio.enviar((clave) => api("POST", "/api/v1/movimientos/conteos", { cuerpo, clave }));
});

const selector = selectorVariantes(document.getElementById("buscador"), agregar, { etiqueta: "Buscar o escanear producto", escaner: true });
actualizar();
envio.recuperar();
