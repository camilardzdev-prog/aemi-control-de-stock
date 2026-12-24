import { api } from "../core/api.js";
import { consulta, dinero, fechaHora, h, insignia, MEDIOS_PAGO, mostrarErrores, paginacion, puede, reemplazarFila, tabla, tablaViva } from "../core/formato.js";
import { cargador } from "../core/carga.js";
import { crearCotizador } from "../core/cotizador.js";
import { aCentavos, aTexto, errorImporte, excedeMaximo, lineaCentavos, MENSAJE_MAXIMO, sumarCentavos } from "../core/decimal.js";
import { cerrarIntencion, claveDe, crearEnvio, mensajeDeError, yaRegistrada } from "../core/intenciones.js";
import { agregarAlCarrito, borradorDeCarga, celdaProducto, celdaSubtotal, conCantidadInvalida, controlCantidad, itemDe, resumirCarga, selectorCliente } from "../core/mayorista.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, esperar, ocupado } from "../core/ui.js";

// variante_id -> {variante, producto, presentacion, cantidadPresentacion, cantidad, precio?, ...}
const carrito = new Map();
let pagina = 1;
const form = document.getElementById("form-venta");
const errorVenta = document.getElementById("error-venta");
let selectorDeCliente = null;

// El precio lo decide el servidor (listas del cliente y escalas por cantidad): el carrito
// pide una cotización cada vez que cambia (core/cotizador.js). Mientras llega, se muestra una
// estimación con el precio base y no se puede confirmar.
const cotizador = crearCotizador({
  items: carrito,
  cliente: () => selectorDeCliente?.cliente(),
  alLinea: pintarPrecio,
  alCambiar: actualizarTotal,
});

const estimadoLinea = (f) => lineaCentavos(f.precio ?? f.variante.precio_venta, f.cantidad) ?? 0n;
const estimadoLocal = () => sumarCentavos([...carrito.values()].map(estimadoLinea));

// Totales en centavos enteros (BigInt) calculados desde el texto de los importes.
function totalEstimado() {
  const cotizacion = cotizador.estado();
  const subtotal = cotizacion.vigente ? aCentavos(cotizacion.subtotal) : estimadoLocal();
  const descuento = aCentavos(form.descuento.value);
  return { subtotal, descuento, total: subtotal - (descuento ?? 0n) };
}

function contenidoPrecio(f) {
  return [
    dinero(f.precio ?? f.variante.precio_venta),
    f.origen === "lista" ? h("small", { text: `lista, desde ${f.escala} u.` }) : null,
    Number(f.precio ?? f.variante.precio_venta) === 0 ? h("small", { class: "aviso-precio", text: "Precio $ 0: se entrega sin cargo." }) : null,
    !f.errorCantidad && f.disponible !== undefined && f.cantidad > f.disponible ? h("small", { class: "campo-error", text: `disponible: ${f.disponible}` }) : null,
  ].filter(Boolean);
}

const subtotalDe = (f) => (f.errorCantidad ? "—" : dinero(f.subtotal ?? estimadoLinea(f)));

function pintarPrecio(f) {
  const fila = vistaCarrito.fila(f.variante.id);
  fila?.querySelector(".precio-linea").replaceChildren(...contenidoPrecio(f));
  fila?.querySelector(".subtotal-linea").replaceChildren(subtotalDe(f));
}

// El carrito se actualiza de a una fila: agregar o quitar un producto no redibuja los demás
// ni pierde lo que se está escribiendo en otra cantidad.
let vistaCarrito = null;
function columnasCarrito() {
  return [
    { titulo: "Producto", celda: celdaProducto },
    { titulo: "Cantidad", celda: (f) => controlCantidad(f, f.producto.nombre, cotizador.invalidar), numero: true },
    { titulo: "Precio", celda: (f) => h("span", { class: "precio-linea" }, ...contenidoPrecio(f)), numero: true },
    { titulo: "Subtotal", celda: (f) => celdaSubtotal(subtotalDe(f)), numero: true },
    { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", "aria-label": `Quitar ${f.producto.nombre}`, text: "✕", onclick: () => quitar(f.variante.id) }) },
  ];
}

function prepararCarrito() {
  vistaCarrito = tablaViva(document.getElementById("carrito"), columnasCarrito(), {
    clave: (f) => f.variante.id,
    vacio: "Buscá los productos de la venta.",
  });
  actualizarTotal();
}

function quitar(varianteId) {
  carrito.delete(varianteId);
  vistaCarrito.quitar(varianteId);
  cotizador.invalidar();
}

function vaciarCarrito() {
  carrito.clear();
  vistaCarrito.vaciar();
  cotizador.descartar();
  form.reset();
  selectorDeCliente?.elegir(null);
}

// Lo que falta para confirmar. El botón queda activo y lleva hasta ahí: con la barra fija del
// celular, el motivo puede estar fuera de la vista.
let pendiente = null;
let descuentoRechazado = null; // {valor, mensaje} del último rechazo del servidor

function actualizarTotal() {
  const cotizacion = cotizador.estado();
  const cantidadMal = conCantidadInvalida(carrito);
  const { subtotal, descuento, total } = totalEstimado();
  const errorDescuento = form.querySelector('[data-error="descuento"]');
  const mensajeDescuento = errorImporte(form.descuento.value)
    || (carrito.size && !cantidadMal && descuento > subtotal ? "No puede superar el subtotal." : null);
  const avisoDescuento = mensajeDescuento || (descuentoRechazado?.valor === form.descuento.value ? descuentoRechazado.mensaje : "");
  errorDescuento.textContent = avisoDescuento;
  errorDescuento.hidden = !avisoDescuento;
  form.descuento.toggleAttribute("aria-invalid", Boolean(avisoDescuento));
  // El servidor rechaza una venta cuyo subtotal pase el máximo: se avisa antes de enviarla.
  const errorTotal = document.getElementById("error-total");
  const excedido = !cantidadMal && excedeMaximo(subtotal);
  const sinCliente = form.metodo_pago.value === "cuenta_corriente" && !selectorDeCliente?.cliente();
  const mensaje = excedido ? `${MENSAJE_MAXIMO} Reducí cantidades o dividí la venta.`
    : cotizacion.error ? `No se pudo calcular el precio: ${cotizacion.error}`
      : sinCliente ? "Para vender a cuenta corriente elegí el cliente." : "";
  errorTotal.replaceChildren(mensaje, ...(cotizacion.error && !excedido
    ? [" ", h("button", { type: "button", class: "boton-enlace", text: "Reintentar", onclick: cotizador.ahora })] : []));
  errorTotal.hidden = !mensaje;
  resumirCarga(carrito.size, carrito.size > 0 && !cantidadMal && !cotizacion.vigente && !cotizacion.error);
  document.getElementById("total").textContent = excedido || cantidadMal ? "—" : dinero(total > 0n ? total : 0n);
  pendiente = cantidadMal ? `#cantidad-${cantidadMal.variante.id}` : excedido ? "#carrito .cantidad" : cotizacion.error ? "#error-total button"
    : sinCliente ? "#cliente-venta input" : mensajeDescuento ? "#v-descuento" : null;
  document.getElementById("confirmar").disabled = envio.bloqueado() || !carrito.size || (!pendiente && !cotizacion.vigente);
}

function agregar(variante, producto) {
  if (envio.enviando()) return;
  vistaCarrito.poner(agregarAlCarrito(carrito, variante, producto)); // solo esa fila
  cotizador.invalidar();
}

const envio = crearEnvio({
  form,
  bloque: document.getElementById("bloque-nueva"),
  boton: document.getElementById("confirmar"),
  cajaError: errorVenta,
  describir: (venta) => `La venta ${venta.comprobante} por ${dinero(venta.total)}`,
  vaciar: vaciarCarrito,
  hayCarga: () => carrito.size > 0,
  alRegistrar: (venta) => {
    if (venta) aviso(`Venta ${venta.comprobante} registrada: ${dinero(venta.total)}.`);
    if (puede("ventas.ver")) cargar();
  },
  alError: (error) => {
    const rechazo = error.campos?.descuento;
    descuentoRechazado = rechazo ? { valor: form.descuento.value, mensaje: rechazo.join(" ") } : null;
    // Cambiaron precios, stock o crédito: se vuelve a cotizar para mostrar lo vigente.
    if (["total_cambio", "stock_insuficiente", "limite_credito_excedido"].includes(error.code)) cotizador.ahora();
  },
  traducir: (error) => {
    if (error.code === "stock_insuficiente") {
      return "Stock insuficiente: " + error.details.items.map((i) => `${i.sku} (disponible ${i.disponible}${i.reservado ? `, ${i.reservado} reservado en pedidos` : ""})`).join(", ");
    }
    if (error.code === "limite_credito_excedido") return `${error.message} Crédito disponible: ${dinero(error.details.disponible)}.`;
    return null;
  },
  alCambiar: actualizarTotal,
  borrador: borradorDeCarga({ nombre: "venta", items: carrito, form, vista: () => vistaCarrito, clientes: () => selectorDeCliente,
    revisar: "Los precios y el stock son los de ahora: revisalos antes de confirmar.", alPoner: cotizador.invalidar }),
});

form.addEventListener("submit", (e) => {
  e.preventDefault();
  if (envio.bloqueado() || !carrito.size) return;
  if (pendiente) { form.querySelector(pendiente)?.focus(); return; }
  if (!cotizador.estado().vigente) return;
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
  envio.enviar((clave) => api("POST", "/api/v1/ventas", { cuerpo, clave }));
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
  if (boton.disabled) return;
  const intencion = `anular-venta:${ventaAnular.id}`;
  ocupado(boton, true, "Anulando…");
  try {
    const { data } = await api("POST", `/api/v1/ventas/${ventaAnular.id}/anular`, { cuerpo: { motivo: formAnular.motivo.value.trim() }, clave: claveDe(intencion) });
    cerrarIntencion(intencion);
    dialogoAnular.close();
    aviso(`Venta ${ventaAnular.comprobante} anulada.`);
    // Solo cambia esa fila (estado y botón). Si ya no está a la vista, o el filtro de estado
    // la deja afuera, se recarga la lista.
    const filtroEstado = document.getElementById("f-estado").value;
    if ((filtroEstado && filtroEstado !== data.estado) || !reemplazarFila(lista, COLUMNAS_VENTAS, data, claveVenta)) cargar();
  } catch (error) {
    if (yaRegistrada(error)) {
      cerrarIntencion(intencion);
      dialogoAnular.close();
      aviso(`La venta ${ventaAnular.comprobante} ya había quedado anulada en un intento anterior.`);
      cargar();
      return;
    }
    mostrarErrores(formAnular, error);
    if (!error.campos || !Object.keys(error.campos).length) aviso(mensajeDeError(error), "error", 8000);
  } finally {
    ocupado(boton, false);
  }
});

const lista = document.getElementById("lista");
const cargarLista = cargador(lista, { filtros: document.getElementById("filtros") });
const claveVenta = (v) => v.id;
const COLUMNAS_VENTAS = [
  { titulo: "Comprobante", celda: (v) => v.comprobante },
  { titulo: "Fecha", celda: (v) => fechaHora(v.fecha) },
  { titulo: "Cliente", celda: (v) => v.cliente_nombre || "—" },
  { titulo: "Vendedor", celda: (v) => v.usuario.nombre },
  { titulo: "Pago", celda: (v) => MEDIOS_PAGO[v.metodo_pago] },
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
        cotizador.invalidar();
      },
    });
  }
  if (puede("ventas.credito")) {
    form.metodo_pago.append(h("option", { value: "cuenta_corriente", text: "Cuenta corriente" }));
  }
  form.metodo_pago.addEventListener("change", actualizarTotal);
  prepararCarrito();
  envio.recuperar();
}
if (puede("ventas.ver")) cargar();
