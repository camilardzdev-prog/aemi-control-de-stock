import { api, ErrorApi, nuevaClave } from "../core/api.js";
import { atributosTexto, consulta, dinero, fechaHora, h, insignia, mostrarErrores, paginacion, puede, reemplazarFila, tabla, tablaViva } from "../core/formato.js";
import { cargador } from "../core/carga.js";
import { aCentavos, aTexto, errorImporte, excedeMaximo, lineaCentavos, MENSAJE_MAXIMO, sumarCentavos } from "../core/decimal.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, esperar, ocupado } from "../core/ui.js";

const carrito = new Map(); // variante_id -> {variante, producto, cantidad}
let clave = nuevaClave();
let pagina = 1;
const form = document.getElementById("form-venta");
const errorVenta = document.getElementById("error-venta");

// Totales en centavos enteros (BigInt) calculados desde el texto de los precios.
function totalEstimado() {
  const subtotal = sumarCentavos([...carrito.values()].map(({ variante, cantidad }) => lineaCentavos(variante.precio_venta, cantidad) ?? 0n));
  const descuento = aCentavos(form.descuento.value);
  return { subtotal, descuento, total: subtotal - (descuento ?? 0n) };
}

// El carrito se actualiza de a una fila: agregar o quitar un producto no redibuja los demás
// ni pierde lo que se está escribiendo en otra cantidad.
let vistaCarrito = null;
function columnasCarrito() {
  return [
    { titulo: "Producto", celda: (f) => h("span", {}, f.producto.nombre, h("br"), h("span", { class: "ayuda", text: [f.variante.sku, atributosTexto(f.variante.atributos)].filter(Boolean).join(" · ") })) },
    { titulo: "Cant.", celda: (f) => h("input", { type: "number", min: 1, max: f.variante.stock_actual, value: f.cantidad, class: "cantidad", "aria-label": `Cantidad de ${f.producto.nombre}`,
        oninput: (e) => { f.cantidad = Math.max(1, Math.min(Math.trunc(Number(e.target.value)) || 1, f.variante.stock_actual)); actualizarTotal(); } }), numero: true },
    { titulo: "Precio", celda: (f) => dinero(f.variante.precio_venta), numero: true },
    { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", "aria-label": `Quitar ${f.producto.nombre}`, text: "✕", onclick: () => quitar(f.variante.id) }) },
  ];
}

function prepararCarrito() {
  vistaCarrito = tablaViva(document.getElementById("carrito"), columnasCarrito(), {
    clave: (f) => f.variante.id,
    vacio: "Buscá productos a la izquierda para agregarlos.",
  });
  actualizarTotal();
}

function quitar(varianteId) {
  carrito.delete(varianteId);
  vistaCarrito.quitar(varianteId);
  actualizarTotal();
}

function vaciarCarrito() {
  carrito.clear();
  vistaCarrito.vaciar();
}

function actualizarTotal() {
  const { subtotal, total } = totalEstimado();
  const errorDescuento = form.querySelector('[data-error="descuento"]');
  const mensajeDescuento = errorImporte(form.descuento.value);
  errorDescuento.textContent = mensajeDescuento || "";
  errorDescuento.hidden = !mensajeDescuento;
  form.descuento.toggleAttribute("aria-invalid", Boolean(mensajeDescuento));
  // El servidor rechaza una venta cuyo subtotal pase el máximo: se avisa antes de enviarla.
  const errorTotal = document.getElementById("error-total");
  const excedido = excedeMaximo(subtotal);
  errorTotal.textContent = excedido ? `${MENSAJE_MAXIMO} Reducí cantidades o dividí la venta.` : "";
  errorTotal.hidden = !excedido;
  document.getElementById("total").textContent = excedido ? "—" : dinero(total > 0n ? total : 0n);
  document.getElementById("confirmar").disabled = carrito.size === 0 || Boolean(mensajeDescuento) || excedido;
}

function agregar(variante, producto) {
  const actual = carrito.get(variante.id);
  if (actual) {
    actual.cantidad = Math.min(actual.cantidad + 1, variante.stock_actual);
    const entrada = vistaCarrito.fila(variante.id)?.querySelector("input.cantidad");
    if (entrada) entrada.value = actual.cantidad; // solo cambia ese número
  } else {
    const fila = { variante, producto, cantidad: 1 };
    carrito.set(variante.id, fila);
    vistaCarrito.poner(fila);
  }
  actualizarTotal();
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!carrito.size) return;
  const boton = document.getElementById("confirmar");
  errorVenta.hidden = true;
  const { total, descuento } = totalEstimado();
  const cuerpo = {
    items: [...carrito.values()].map((f) => ({ variante_id: f.variante.id, cantidad: f.cantidad })),
    metodo_pago: form.metodo_pago.value,
    descuento: form.descuento.value.trim() ? aTexto(descuento) : null,
    cliente_nombre: form.cliente_nombre.value.trim() || null,
    total_esperado: aTexto(total > 0n ? total : 0n),
  };
  if (cuerpo.descuento === null) delete cuerpo.descuento;
  ocupado(boton, true, "Registrando…");
  try {
    const { data } = await api("POST", "/api/v1/ventas", { cuerpo, clave });
    aviso(`Venta ${data.comprobante} registrada: ${dinero(data.total)}.`);
    vaciarCarrito();
    form.reset();
    clave = nuevaClave();
    actualizarTotal();
    cargar();
  } catch (error) {
    if (error instanceof ErrorApi) mostrarErrores(form, error);
    let texto = error.message;
    if (error.code === "stock_insuficiente") {
      texto = "Stock insuficiente: " + error.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ");
    }
    errorVenta.textContent = texto;
    errorVenta.hidden = false;
    // Si los datos cambiaron (precio o stock), la próxima confirmación es una intención nueva.
    if (["total_cambio", "stock_insuficiente"].includes(error.code)) clave = nuevaClave();
  } finally {
    ocupado(boton, false);
    actualizarTotal();
  }
});

form.descuento.addEventListener("input", actualizarTotal);

// ------------------------------------------------------------------ historial y anulación
const dialogoAnular = document.getElementById("dialogo-anular");
const formAnular = document.getElementById("form-anular");
let ventaAnular = null;
dialogoAnular.querySelectorAll("[data-cerrar]").forEach((b) => b.addEventListener("click", () => dialogoAnular.close()));

formAnular.addEventListener("submit", async (e) => {
  e.preventDefault();
  const boton = formAnular.querySelector("[type=submit]");
  ocupado(boton, true, "Anulando…");
  try {
    const { data } = await api("POST", `/api/v1/ventas/${ventaAnular.id}/anular`, { cuerpo: { motivo: formAnular.motivo.value.trim() }, clave: nuevaClave() });
    dialogoAnular.close();
    aviso(`Venta ${ventaAnular.comprobante} anulada.`);
    // Solo cambia esa fila (estado y botón). Si ya no está a la vista, o el filtro de estado
    // la deja afuera, se recarga la lista.
    const filtroEstado = document.getElementById("f-estado").value;
    if ((filtroEstado && filtroEstado !== data.estado) || !reemplazarFila(lista, COLUMNAS_VENTAS, data, claveVenta)) cargar();
  } catch (error) {
    mostrarErrores(formAnular, error);
    if (!error.campos || !Object.keys(error.campos).length) aviso(error.message, "error");
  } finally {
    ocupado(boton, false);
  }
});

const lista = document.getElementById("lista");
const cargarLista = cargador(lista);
const claveVenta = (v) => v.id;
const COLUMNAS_VENTAS = [
  { titulo: "Comprobante", celda: (v) => v.comprobante },
  { titulo: "Fecha", celda: (v) => fechaHora(v.fecha) },
  { titulo: "Cliente", celda: (v) => v.cliente_nombre || "—" },
  { titulo: "Vendedor", celda: (v) => v.usuario.nombre },
  { titulo: "Pago", celda: (v) => v.metodo_pago },
  { titulo: "Total", celda: (v) => dinero(v.total), numero: true },
  { titulo: "Estado", celda: (v) => insignia(v.estado) },
  ...(puede("ventas.anular") ? [{ titulo: "", celda: (v) => (v.estado === "confirmada"
    ? h("button", { type: "button", class: "boton boton-peligro boton-chico", text: "Anular", onclick: () => { ventaAnular = v; formAnular.reset(); dialogoAnular.showModal(); } })
    : "") }] : []),
];

function cargar() {
  const filtros = Object.fromEntries(new FormData(document.getElementById("filtros")));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/ventas?${consulta({ ...filtros, pagina, por_pagina: 15 })}`, { signal });
    return [
      tabla(COLUMNAS_VENTAS, r.data, { vacio: "No hay ventas con esos filtros.", clave: claveVenta }),
      paginacion(r.meta, (n) => { pagina = n; cargar(); }),
    ];
  });
}

const formFiltros = document.getElementById("filtros");
const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
formFiltros.addEventListener("input", filtrar); // el nombre del cliente espera a que termines de escribir
formFiltros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });

if (puede("ventas.registrar")) {
  document.getElementById("bloque-nueva").hidden = false;
  selectorVariantes(document.getElementById("buscador"), agregar, { soloConStock: true });
  prepararCarrito();
}
if (puede("ventas.ver")) cargar();
