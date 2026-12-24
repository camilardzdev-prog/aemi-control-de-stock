// Pedidos / presupuestos: alta con cotización del servidor (lista del cliente y escalas),
// reserva opcional, conversión en venta (valida stock al confirmar) y cancelación.
import { api } from "../core/api.js";
import { cargador } from "../core/carga.js";
import { crearCotizador } from "../core/cotizador.js";
import { aCentavos, aTexto, errorImporte } from "../core/decimal.js";
import { abrirDetalle, abrirFormulario, datosDefinicion } from "../core/dialogo.js";
import { consulta, dinero, fechaHora, h, mostrarErrores, numero, paginacion, PAGOS_AL_CONTADO, puede, tabla, tablaViva } from "../core/formato.js";
import { cerrarIntencion, conIntencion, crearEnvio, mensajeDeError } from "../core/intenciones.js";
import { agregarAlCarrito, borradorDeCarga, celdaProducto, celdaSubtotal, conCantidadInvalida, controlCantidad, itemDe, resumirCarga, selectorCliente } from "../core/mayorista.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, esperar } from "../core/ui.js";

const ESTADOS = { abierto: "Abierto", reservado: "Reservado", convertido: "Convertido en venta", cancelado: "Cancelado" };
const registrar = puede("pedidos.registrar");

// ------------------------------------------------------------------ alta
const items = new Map();
const form = document.getElementById("form-pedido");
let vista = null;
let clientes = null;

// Solo se puede guardar el importe que cotizó el servidor para lo que está en pantalla.
const cotizador = crearCotizador({
  items,
  cliente: () => clientes?.cliente(),
  alLinea: (f) => {
    const fila = vista.fila(f.variante.id);
    fila?.querySelector(".precio-linea").replaceChildren(...precioDe(f));
    fila?.querySelector(".subtotal-linea").replaceChildren(subtotalDe(f));
  },
  alCambiar: pintarTotal,
});

const subtotalDe = (f) => (f.errorCantidad ? "—" : f.subtotal ? dinero(f.subtotal) : "…");

function precioDe(f) {
  return [f.precio ? dinero(f.precio) : "…", f.origen === "lista" ? h("small", { text: `lista, desde ${f.escala} u.` }) : null,
    f.precio && Number(f.precio) === 0 ? h("small", { class: "aviso-precio", text: "Precio $ 0: se entrega sin cargo." }) : null,
    !f.errorCantidad && f.disponible !== undefined && f.cantidad > f.disponible ? h("small", { class: "campo-error", text: `disponible: ${f.disponible}` }) : null].filter(Boolean);
}

function pintarTotal() {
  const cotizacion = cotizador.estado();
  const cantidadMal = conCantidadInvalida(items);
  const error = document.getElementById("error-cotizacion");
  error.replaceChildren(...(cotizacion.error ? [`No se pudo cotizar: ${cotizacion.error} `,
    h("button", { type: "button", class: "boton-enlace", text: "Reintentar", onclick: cotizador.ahora })] : []));
  error.hidden = !cotizacion.error;
  document.getElementById("subtotal").textContent = cotizacion.vigente ? dinero(cotizacion.subtotal)
    : cotizacion.error || items.size ? "—" : dinero("0");
  resumirCarga(items.size, items.size > 0 && !cantidadMal && !cotizacion.vigente && !cotizacion.error);
  document.getElementById("guardar-pedido").disabled = envio.bloqueado() || !items.size || (!cantidadMal && !cotizacion.vigente && !cotizacion.error);
}

function prepararAlta() {
  vista = tablaViva(document.getElementById("items"), [
    { titulo: "Producto", celda: celdaProducto },
    { titulo: "Cantidad", celda: (f) => controlCantidad(f, f.producto.nombre, cotizador.invalidar), numero: true },
    { titulo: "Precio", celda: (f) => h("span", { class: "precio-linea" }, ...precioDe(f)), numero: true },
    { titulo: "Subtotal", celda: (f) => celdaSubtotal(subtotalDe(f)), numero: true },
    { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", text: "✕", "aria-label": `Quitar ${f.producto.nombre}`,
      onclick: () => { items.delete(f.variante.id); vista.quitar(f.variante.id); cotizador.invalidar(); } }) },
  ], { clave: (f) => f.variante.id, vacio: "Buscá los productos del pedido." });
  clientes = selectorCliente(document.getElementById("cliente-pedido"), {
    ayuda: "Se cotiza con la lista de precios del cliente.", alCambiar: cotizador.invalidar });
  selectorVariantes(document.getElementById("buscador"), (variante, producto) => {
    if (envio.enviando()) return;
    vista.poner(agregarAlCarrito(items, variante, producto));
    cotizador.invalidar();
  });
  pintarTotal();
}

const envio = crearEnvio({
  form,
  bloque: document.getElementById("bloque-nuevo"),
  boton: document.getElementById("guardar-pedido"),
  cajaError: document.getElementById("error-pedido"),
  texto: "Guardando…",
  describir: (p) => `El pedido ${p.comprobante} por ${dinero(p.subtotal)}`,
  hayCarga: () => items.size > 0,
  vaciar: () => { items.clear(); vista.vaciar(); cotizador.descartar(); form.reset(); clientes.elegir(null); },
  alRegistrar: (p) => {
    if (p) aviso(`Pedido ${p.comprobante} guardado${p.estado === "reservado" ? " y reservado" : ""}: ${dinero(p.subtotal)}.`);
    cargar();
  },
  alError: (error) => { if (["total_cambio", "stock_insuficiente"].includes(error.code)) cotizador.ahora(); },
  traducir: (error) => (error.code === "stock_insuficiente"
    ? `Stock insuficiente para reservar: ${error.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ")}.`
    : null),
  alCambiar: pintarTotal,
  borrador: borradorDeCarga({ nombre: "pedido", items, form, vista: () => vista, clientes: () => clientes,
    revisar: "Los precios y el stock son los de ahora: revisalos antes de confirmar.", alPoner: cotizador.invalidar }),
});

form.addEventListener("submit", (e) => {
  e.preventDefault();
  const cotizacion = cotizador.estado();
  if (envio.bloqueado() || !items.size) return;
  const cantidadMal = conCantidadInvalida(items);
  if (cantidadMal) { document.getElementById(`cantidad-${cantidadMal.variante.id}`).focus(); return; }
  if (cotizacion.error) { document.querySelector("#error-cotizacion button").focus(); return; }
  if (!cotizacion.vigente) return;
  const cuerpo = {
    items: [...items.values()].map(itemDe),
    cliente_id: clientes.cliente()?.id ?? null,
    valido_hasta: form.valido_hasta.value || null,
    reservar: form.reservar.checked,
    notas: form.notas.value.trim() || null,
    total_esperado: cotizacion.subtotal,
  };
  envio.enviar((clave) => api("POST", "/api/v1/pedidos", { cuerpo, clave }));
});

// ------------------------------------------------------------------ listado y acciones
const lista = document.getElementById("lista");
const cargarLista = cargador(lista, { filtros: document.getElementById("filtros") });
let pagina = 1;

function cargar() {
  const filtros = Object.fromEntries(new FormData(document.getElementById("filtros")));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/pedidos?${consulta({ ...filtros, pagina, por_pagina: 15 })}`, { signal });
    return [tabla([
      { titulo: "Pedido", celda: (p) => h("button", { type: "button", class: "boton-enlace comprobante", text: p.comprobante, onclick: () => verDetalle(p.id) }) },
      { titulo: "Fecha", celda: (p) => fechaHora(p.fecha) },
      { titulo: "Cliente", celda: (p) => p.cliente?.nombre || "—" },
      { titulo: "Válido hasta", celda: (p) => (p.valido_hasta ? p.valido_hasta.split("-").reverse().join("/") + (p.vencido && ["abierto", "reservado"].includes(p.estado) ? " (vencido)" : "") : "—") },
      { titulo: "Subtotal", celda: (p) => dinero(p.subtotal), numero: true },
      { titulo: "Estado", celda: (p) => ESTADOS[p.estado] },
    ], r.data, { vacio: "No hay pedidos con esos filtros." }), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

async function verDetalle(id) {
  let p;
  try {
    ({ data: p } = await api("GET", `/api/v1/pedidos/${id}`));
  } catch (error) {
    aviso(error.message, "error");
    return;
  }
  const abierto = p.estado === "abierto" || p.estado === "reservado";
  const accion = (texto, fn, clase = "boton-secundario") => h("button", { type: "button", class: `boton ${clase} boton-chico`, text: texto, onclick: fn });
  const dialogo = abrirDetalle(`Pedido ${p.comprobante}`,
    datosDefinicion([
      ["Estado", ESTADOS[p.estado]], ["Cliente", p.cliente?.nombre || "Sin cliente"], ["Lista de precios", p.lista?.nombre || "Base"],
      ["Fecha", fechaHora(p.fecha)], ["Válido hasta", p.valido_hasta ? p.valido_hasta.split("-").reverse().join("/") : "Sin vencimiento"],
      ["Preparó", p.usuario.nombre], ["Notas", p.notas],
      ...(p.cancelacion ? [["Motivo de cancelación", p.cancelacion.motivo]] : []),
    ]),
    tabla([
      { titulo: "Producto", celda: (i) => h("span", {}, i.producto, h("br"), h("span", { class: "ayuda", text: i.sku }), abierto && !i.activo ? h("small", { class: "campo-error", text: " desactivado" }) : null) },
      { titulo: "Cantidad", celda: (i) => (i.presentacion ? `${numero(i.presentacion.cantidad)} × ${i.presentacion.nombre} (${numero(i.cantidad)} u.)` : `${numero(i.cantidad)} u.`), numero: true },
      { titulo: "Precio", celda: (i) => dinero(i.precio_unitario), numero: true },
      { titulo: "Subtotal", celda: (i) => dinero(i.subtotal), numero: true },
      ...(abierto ? [{ titulo: "Stock hoy", celda: (i) => numero(i.stock_actual), numero: true }] : []),
    ], p.items),
    h("p", { class: "total-grande", text: `Subtotal ${dinero(p.subtotal)}` }),
    abierto && p.items.some((i) => !i.activo) ? h("p", { class: "ayuda", text: p.estado === "reservado"
      ? "Hay productos desactivados después de armar el pedido. Como el stock ya está reservado, podés entregarlo igual (convertirlo en venta) o liberar la reserva."
      : "Hay productos desactivados: para reservar o convertir este pedido, activalos de nuevo o armá otro sin ellos." }) : null,
    registrar && abierto ? h("div", { class: "acciones" },
      p.estado === "abierto" ? accion("Reservar stock", () => cambiar(p, "reservar", dialogo)) : accion("Liberar reserva", () => cambiar(p, "liberar", dialogo)),
      puede("ventas.registrar") ? accion("Convertir en venta", () => convertir(p, dialogo), "boton-primario") : null,
      accion("Cancelar pedido", () => cancelar(p, dialogo), "boton-peligro")) : null);
}

async function cambiar(p, que, dialogo) {
  if (dialogo.inert) return;
  dialogo.inert = true;
  // Reservar y liberar se deshacen entre sí: la clave de una no sobrevive a la otra.
  cerrarIntencion(`pedido-${que === "reservar" ? "liberar" : "reservar"}:${p.id}`);
  try {
    await conIntencion(`pedido-${que}:${p.id}`, (clave) => api("POST", `/api/v1/pedidos/${p.id}/${que}`, { cuerpo: {}, clave }));
    aviso(que === "reservar" ? "Stock reservado para el pedido." : "Reserva liberada.");
    dialogo.close();
    cargar();
  } catch (error) {
    aviso(error.code === "stock_insuficiente"
      ? `No alcanza el stock: ${error.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ")}.`
      : mensajeDeError(error), "error", 8000);
  } finally {
    dialogo.inert = false;
  }
}

// El total que se confirma es SIEMPRE el que está a la vista: con los precios del presupuesto
// ya se conoce; con los actuales se pide al servidor antes de habilitar el botón.
function convertir(p, dialogo) {
  dialogo.close();
  const opciones = [...PAGOS_AL_CONTADO, ...(puede("ventas.credito") && p.cliente ? [["cuenta_corriente", "Cuenta corriente"]] : [])];
  const total = h("p", { class: "total-grande" });
  const detalle = h("p", { class: "ayuda" });
  let actual = null; // subtotal con los precios de hoy, según el servidor
  let consulta = null;
  let error = null;
  let formulario = null;

  const subtotal = () => (formulario.elements.recalcular.checked ? actual?.subtotal ?? null : p.subtotal);

  function pintar() {
    const base = subtotal();
    const escrito = formulario.elements.descuento.value;
    const neto = base === null || errorImporte(escrito) ? null : aCentavos(base) - aCentavos(escrito);
    const valido = neto !== null && neto >= 0n;
    total.textContent = `Total a registrar: ${valido ? dinero(neto) : "—"}`;
    if (error) detalle.replaceChildren(`${error} `, h("button", { type: "button", class: "boton-enlace", text: "Reintentar", onclick: cotizarHoy }));
    else if (!formulario.elements.recalcular.checked) detalle.textContent = "Con los precios del presupuesto.";
    else if (!actual) detalle.textContent = "Calculando con los precios actuales…";
    else detalle.textContent = `Con los precios actuales (${actual.lista ? `lista ${actual.lista.nombre}` : "precio base"}): ${dinero(actual.subtotal)}. El presupuesto era de ${dinero(p.subtotal)}.`;
    formulario.querySelector("[type=submit]").disabled = !valido || formulario.inert;
  }

  function revisarDescuento() {
    const { value } = formulario.elements.descuento;
    const base = subtotal();
    const falla = errorImporte(value) || (base !== null && aCentavos(value) > aCentavos(base) ? "No puede superar el subtotal." : null);
    mostrarErrores(formulario, falla && { campos: { descuento: [falla] } });
    pintar();
  }

  async function cotizarHoy() {
    const propia = consulta = {};
    actual = null;
    error = null;
    pintar();
    try {
      const { data } = await api("GET", `/api/v1/pedidos/${p.id}/cotizacion`);
      if (consulta === propia) actual = data;
    } catch (e) {
      if (consulta === propia) error = e.message;
    }
    if (consulta === propia) pintar();
  }

  const ventana = abrirFormulario({
    titulo: `Convertir ${p.comprobante} en venta`,
    intro: h("div", { "aria-live": "polite" },
      h("p", { class: "ayuda", text: `Se registra la venta y se descuenta el stock en este momento.${p.vencido ? " El presupuesto venció: se usan los precios actuales." : ""}` }),
      total, detalle),
    campos: [
      { nombre: "metodo_pago", etiqueta: "Medio de pago", tipo: "select", opciones, valor: "efectivo" },
      { nombre: "descuento", etiqueta: "Descuento (opcional)", ayuda: document.getElementById("bloque-nuevo").dataset.ayudaDescuento, atributos: { inputmode: "decimal" } },
      { nombre: "recalcular", etiqueta: "Usar los precios actuales de la lista (obligatorio si el presupuesto venció)", tipo: "checkbox", valor: p.vencido },
    ],
    textoBoton: "Registrar venta",
    intencion: `pedido-convertir:${p.id}`,
    alRecuperar: ({ venta }) => { cargar(); return `La venta ${venta.comprobante} por ${dinero(venta.total)}`; },
    alGuardar: async (datos, claveIdem) => {
      const mensaje = datos.descuento ? errorImporte(datos.descuento) : null;
      if (mensaje) throw Object.assign(new Error(mensaje), { campos: { descuento: [mensaje] } });
      const base = subtotal();
      if (base === null) throw new Error("Esperá a ver el importe con los precios actuales antes de registrar la venta.");
      const rebaja = datos.descuento ? aCentavos(datos.descuento) : 0n;
      const cuerpo = { metodo_pago: datos.metodo_pago, recalcular: datos.recalcular, total_esperado: aTexto(aCentavos(base) - rebaja) };
      if (rebaja) cuerpo.descuento = aTexto(rebaja);
      try {
        const { data } = await api("POST", `/api/v1/pedidos/${p.id}/convertir`, { cuerpo, clave: claveIdem });
        aviso(`Venta ${data.venta.comprobante} registrada por ${dinero(data.venta.total)}.`);
        cargar();
      } catch (e) {
        if (e.code === "total_cambio") {
          e.message = `Los precios cambiaron: el total pasó de ${dinero(e.details.total_esperado)} a ${dinero(e.details.total_actual)}. No se registró nada; revisá el importe y confirmá de nuevo.`;
          cotizarHoy();
        } else if (e.code === "presupuesto_vencido") {
          e.message = "El presupuesto venció: revisá el importe con los precios actuales y confirmá de nuevo.";
          formulario.elements.recalcular.checked = true;
          cotizarHoy();
        } else if (e.code === "stock_insuficiente") {
          e.message = `Stock insuficiente: ${e.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ")}.`;
        }
        throw e;
      }
    },
    alTerminar: pintar,
  });
  formulario = ventana.querySelector("form");
  formulario.elements.descuento.addEventListener("input", revisarDescuento);
  formulario.elements.recalcular.addEventListener("change", () => {
    if (formulario.elements.recalcular.checked) cotizarHoy();
    else { consulta = null; error = null; pintar(); }
  });
  if (p.vencido) cotizarHoy();
  else pintar();
}

function cancelar(p, dialogo) {
  dialogo.close();
  abrirFormulario({
    titulo: `Cancelar ${p.comprobante}`,
    intro: "El pedido queda cancelado en el historial y, si tenía reserva, el stock vuelve a estar disponible.",
    campos: [{ nombre: "motivo", etiqueta: "Motivo", tipo: "textarea", requerido: true, atributos: { maxlength: 255 } }],
    textoBoton: "Cancelar pedido",
    intencion: `pedido-cancelar:${p.id}`,
    alRecuperar: () => { cargar(); return "La cancelación de este pedido"; },
    peligro: true,
    alGuardar: async (datos, claveIdem) => {
      await api("POST", `/api/v1/pedidos/${p.id}/cancelar`, { cuerpo: { motivo: datos.motivo }, clave: claveIdem });
      aviso("Pedido cancelado.");
      cargar();
    },
  });
}

const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
document.getElementById("filtros").addEventListener("input", filtrar);
document.getElementById("filtros").addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
if (registrar) {
  document.getElementById("bloque-nuevo").hidden = false;
  prepararAlta();
  envio.recuperar();
}
cargar();
