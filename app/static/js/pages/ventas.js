import { api, ErrorApi, esCancelado, nuevaClave } from "../core/api.js";
import { atributosTexto, consulta, dinero, fechaHora, h, insignia, mostrarErrores, paginacion, puede, reemplazarFila, tabla, tablaViva } from "../core/formato.js";
import { cargador } from "../core/carga.js";
import { aCentavos, aTexto, errorImporte, excedeMaximo, lineaCentavos, MENSAJE_MAXIMO, sumarCentavos } from "../core/decimal.js";
import { agregarAlCarrito, controlCantidad, itemDe, selectorCliente } from "../core/mayorista.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, esperar, ocupado } from "../core/ui.js";

// variante_id -> {variante, producto, presentacion, cantidadPresentacion, cantidad, precio?, ...}
const carrito = new Map();
let clave = nuevaClave();
let pagina = 1;
const form = document.getElementById("form-venta");
const errorVenta = document.getElementById("error-venta");
let selectorDeCliente = null;

// El precio lo decide el servidor (listas del cliente y escalas por cantidad): el carrito
// pide una cotización cada vez que cambia (con espera y cancelando la anterior). Mientras
// llega, se muestra una estimación con el precio base y no se puede confirmar.
let cotizacion = { subtotal: null, vigente: false, error: null };
let cotizando = null;
let registrando = false;
const bloqueVenta = document.getElementById("bloque-nueva");

function estimadoLocal() {
  return sumarCentavos([...carrito.values()].map((f) => lineaCentavos(f.precio ?? f.variante.precio_venta, f.cantidad) ?? 0n));
}

// Totales en centavos enteros (BigInt) calculados desde el texto de los importes.
function totalEstimado() {
  const subtotal = cotizacion.vigente ? aCentavos(cotizacion.subtotal) : estimadoLocal();
  const descuento = aCentavos(form.descuento.value);
  return { subtotal, descuento, total: subtotal - (descuento ?? 0n) };
}

function contenidoPrecio(f) {
  return [
    dinero(f.precio ?? f.variante.precio_venta),
    f.origen === "lista" ? h("small", { text: `lista, desde ${f.escala} u.` }) : null,
    f.disponible !== undefined && f.cantidad > f.disponible ? h("small", { class: "campo-error", text: `disponible: ${f.disponible}` }) : null,
  ].filter(Boolean);
}

function pintarPrecio(f) {
  vistaCarrito.fila(f.variante.id)?.querySelector(".precio-linea")?.replaceChildren(...contenidoPrecio(f));
}

async function cotizar() {
  cotizando?.abort();
  cotizando = null;
  cotizacion = { subtotal: null, vigente: false, error: null };
  if (!carrito.size) { actualizarTotal(); return; }
  const controlador = new AbortController();
  cotizando = controlador;
  actualizarTotal();
  try {
    const { data } = await api("POST", "/api/v1/ventas/cotizar", {
      cuerpo: { items: [...carrito.values()].map(itemDe), cliente_id: selectorDeCliente?.cliente()?.id ?? null },
      signal: controlador.signal,
    });
    if (cotizando !== controlador) return;
    for (const linea of data.items) {
      const f = carrito.get(linea.variante_id);
      if (!f) continue;
      Object.assign(f, { precio: linea.precio_unitario, origen: linea.origen_precio, escala: linea.escala_desde, disponible: linea.disponible });
      pintarPrecio(f);
    }
    cotizacion = { subtotal: data.subtotal, vigente: true, error: null };
  } catch (error) {
    if (esCancelado(error) || cotizando !== controlador) return;
    cotizacion = { subtotal: null, vigente: false, error: error.message };
  }
  actualizarTotal();
}
const programarCotizacion = esperar(cotizar, 250);

function cotizarAlCambiar() {
  // Invalidar ahora, incluso si la solicitud anterior ya estaba resolviéndose.
  cotizando?.abort();
  cotizando = null;
  cotizacion = { subtotal: null, vigente: false, error: null };
  actualizarTotal();
  programarCotizacion.cancelar();
  if (carrito.size) programarCotizacion();
}

// El carrito se actualiza de a una fila: agregar o quitar un producto no redibuja los demás
// ni pierde lo que se está escribiendo en otra cantidad.
let vistaCarrito = null;
function columnasCarrito() {
  return [
    { titulo: "Producto", celda: (f) => h("span", {}, f.producto.nombre, h("br"), h("span", { class: "ayuda", text: [f.variante.sku, atributosTexto(f.variante.atributos)].filter(Boolean).join(" · ") })) },
    { titulo: "Cantidad", celda: (f) => controlCantidad(f, f.producto.nombre, () => { cotizarAlCambiar(); }), numero: true },
    { titulo: "Precio", celda: (f) => h("span", { class: "precio-linea" }, ...contenidoPrecio(f)), numero: true },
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
  cotizarAlCambiar();
}

function vaciarCarrito() {
  programarCotizacion.cancelar();
  carrito.clear();
  vistaCarrito.vaciar();
  cotizando?.abort();
  cotizando = null;
  cotizacion = { subtotal: null, vigente: false, error: null };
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
  const sinCliente = form.metodo_pago.value === "cuenta_corriente" && !selectorDeCliente?.cliente();
  const mensaje = excedido ? `${MENSAJE_MAXIMO} Reducí cantidades o dividí la venta.`
    : cotizacion.error ? `No se pudo calcular el precio: ${cotizacion.error}`
      : sinCliente ? "Para vender a cuenta corriente elegí el cliente." : "";
  errorTotal.textContent = mensaje;
  errorTotal.hidden = !mensaje;
  const calculando = carrito.size > 0 && !cotizacion.vigente && !cotizacion.error;
  document.getElementById("total").textContent = excedido ? "—" : `${dinero(total > 0n ? total : 0n)}${calculando ? " (calculando…)" : ""}`;
  document.getElementById("confirmar").disabled = registrando || carrito.size === 0 || Boolean(mensajeDescuento) || excedido || sinCliente || !cotizacion.vigente;
}

function agregar(variante, producto) {
  if (registrando) return;
  vistaCarrito.poner(agregarAlCarrito(carrito, variante, producto)); // solo esa fila
  cotizarAlCambiar();
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (registrando || !carrito.size || !cotizacion.vigente) return;
  const boton = document.getElementById("confirmar");
  errorVenta.hidden = true;
  const { total, descuento } = totalEstimado();
  const cliente = selectorDeCliente?.cliente();
  const cuerpo = {
    items: [...carrito.values()].map(itemDe),
    metodo_pago: form.metodo_pago.value,
    descuento: form.descuento.value.trim() ? aTexto(descuento) : null,
    cliente_id: cliente?.id ?? null,
    cliente_nombre: cliente ? null : form.cliente_nombre.value.trim() || null,
    total_esperado: aTexto(total > 0n ? total : 0n),
  };
  for (const k of ["descuento", "cliente_id", "cliente_nombre"]) if (cuerpo[k] === null) delete cuerpo[k];
  registrando = true;
  bloqueVenta.inert = true;
  ocupado(boton, true, "Registrando…");
  try {
    const { data } = await api("POST", "/api/v1/ventas", { cuerpo, clave });
    aviso(`Venta ${data.comprobante} registrada: ${dinero(data.total)}.`);
    vaciarCarrito();
    form.reset();
    selectorDeCliente?.elegir(null);
    clave = nuevaClave();
    actualizarTotal();
    cargar();
  } catch (error) {
    if (error instanceof ErrorApi) mostrarErrores(form, error);
    let texto = error.message;
    if (error.code === "stock_insuficiente") {
      texto = "Stock insuficiente: " + error.details.items.map((i) => `${i.sku} (disponible ${i.disponible}${i.reservado ? `, ${i.reservado} reservado en pedidos` : ""})`).join(", ");
    } else if (error.code === "limite_credito_excedido") {
      texto = `${error.message} Crédito disponible: ${dinero(error.details.disponible)}.`;
    }
    errorVenta.textContent = texto;
    errorVenta.hidden = false;
    // Si los datos cambiaron (precio o stock), la próxima confirmación es una intención nueva.
    if (["total_cambio", "stock_insuficiente", "limite_credito_excedido"].includes(error.code)) {
      clave = nuevaClave();
      cotizar();
    }
  } finally {
    registrando = false;
    bloqueVenta.inert = false;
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
  if (puede("clientes.ver")) {
    selectorDeCliente = selectorCliente(document.getElementById("cliente-venta"), {
      ayuda: "Con cliente se aplica su lista de precios. Sin cliente, precio base.",
      alCambiar: (cliente) => {
        document.getElementById("campo-cliente-nombre").hidden = Boolean(cliente);
        cotizarAlCambiar();
      },
    });
  }
  if (puede("ventas.credito")) {
    form.metodo_pago.append(h("option", { value: "cuenta_corriente", text: "Cuenta corriente" }));
  }
  form.metodo_pago.addEventListener("change", actualizarTotal);
  prepararCarrito();
}
if (puede("ventas.ver")) cargar();
