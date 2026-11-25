// Pedidos / presupuestos: alta con cotización del servidor (lista del cliente y escalas),
// reserva opcional, conversión en venta (valida stock al confirmar) y cancelación.
import { api, ErrorApi, esCancelado, nuevaClave } from "../core/api.js";
import { cargador } from "../core/carga.js";
import { aCentavos, aTexto, errorImporte } from "../core/decimal.js";
import { abrirDetalle, abrirFormulario, datosDefinicion } from "../core/dialogo.js";
import { atributosTexto, consulta, dinero, fechaHora, h, mostrarErrores, numero, paginacion, puede, tabla, tablaViva } from "../core/formato.js";
import { agregarAlCarrito, controlCantidad, itemDe, selectorCliente } from "../core/mayorista.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, esperar, ocupado } from "../core/ui.js";

const ESTADOS = { abierto: "Abierto", reservado: "Reservado", convertido: "Convertido en venta", cancelado: "Cancelado" };
const PAGOS = [["efectivo", "Efectivo"], ["transferencia", "Transferencia"], ["debito", "Débito"], ["credito", "Crédito"], ["otro", "Otro"]];
const registrar = puede("pedidos.registrar");

// ------------------------------------------------------------------ alta
const items = new Map();
const form = document.getElementById("form-pedido");
let clave = nuevaClave();
let vista = null;
let clientes = null;
let cotizacion = { subtotal: null, vigente: false };
let cotizando = null;

function precioDe(f) {
  return [f.precio ? dinero(f.precio) : "…", f.origen === "lista" ? h("small", { text: `lista, desde ${f.escala} u.` }) : null,
    f.disponible !== undefined && f.cantidad > f.disponible ? h("small", { class: "campo-error", text: `disponible: ${f.disponible}` }) : null].filter(Boolean);
}

async function cotizar() {
  cotizando?.abort();
  cotizacion = { subtotal: null, vigente: false };
  const error = document.getElementById("error-cotizacion");
  error.hidden = true;
  if (!items.size) { pintarTotal(); return; }
  const controlador = new AbortController();
  cotizando = controlador;
  pintarTotal();
  try {
    const { data } = await api("POST", "/api/v1/ventas/cotizar", {
      cuerpo: { items: [...items.values()].map(itemDe), cliente_id: clientes?.cliente()?.id ?? null }, signal: controlador.signal });
    if (cotizando !== controlador) return;
    for (const linea of data.items) {
      const f = items.get(linea.variante_id);
      if (!f) continue;
      Object.assign(f, { precio: linea.precio_unitario, origen: linea.origen_precio, escala: linea.escala_desde, disponible: linea.disponible });
      vista.fila(f.variante.id)?.querySelector(".precio-linea")?.replaceChildren(...precioDe(f));
    }
    cotizacion = { subtotal: data.subtotal, vigente: true };
  } catch (e) {
    if (esCancelado(e) || cotizando !== controlador) return;
    error.textContent = `No se pudo cotizar: ${e.message}`;
    error.hidden = false;
  }
  pintarTotal();
}
const cotizarAlCambiar = esperar(cotizar, 250);

function pintarTotal() {
  document.getElementById("subtotal").textContent = cotizacion.vigente ? dinero(cotizacion.subtotal) : items.size ? "Calculando…" : dinero("0");
  document.getElementById("guardar-pedido").disabled = !items.size || !cotizacion.vigente;
}

function prepararAlta() {
  vista = tablaViva(document.getElementById("items"), [
    { titulo: "Producto", celda: (f) => h("span", {}, f.producto.nombre, h("br"), h("span", { class: "ayuda", text: [f.variante.sku, atributosTexto(f.variante.atributos)].filter(Boolean).join(" · ") })) },
    { titulo: "Cantidad", celda: (f) => controlCantidad(f, f.producto.nombre, cotizarAlCambiar), numero: true },
    { titulo: "Precio", celda: (f) => h("span", { class: "precio-linea" }, ...precioDe(f)), numero: true },
    { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", text: "✕", "aria-label": `Quitar ${f.producto.nombre}`,
      onclick: () => { items.delete(f.variante.id); vista.quitar(f.variante.id); cotizarAlCambiar(); } }) },
  ], { clave: (f) => f.variante.id, vacio: "Buscá los productos del pedido." });
  clientes = selectorCliente(document.getElementById("cliente-pedido"), {
    ayuda: "Se cotiza con la lista de precios del cliente.", alCambiar: cotizarAlCambiar });
  selectorVariantes(document.getElementById("buscador"), (variante, producto) => {
    vista.poner(agregarAlCarrito(items, variante, producto));
    cotizarAlCambiar();
  });
  pintarTotal();
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const errorPedido = document.getElementById("error-pedido");
  errorPedido.hidden = true;
  const boton = document.getElementById("guardar-pedido");
  ocupado(boton, true, "Guardando…");
  try {
    const cuerpo = {
      items: [...items.values()].map(itemDe),
      cliente_id: clientes.cliente()?.id ?? null,
      valido_hasta: form.valido_hasta.value || null,
      reservar: form.reservar.checked,
      notas: form.notas.value.trim() || null,
    };
    const { data } = await api("POST", "/api/v1/pedidos", { cuerpo, clave });
    aviso(`Pedido ${data.comprobante} guardado${data.estado === "reservado" ? " y reservado" : ""}: ${dinero(data.subtotal)}.`);
    items.clear(); vista.vaciar(); form.reset(); clientes.elegir(null); clave = nuevaClave();
    cotizacion = { subtotal: null, vigente: false };
    cargar();
  } catch (error) {
    if (error instanceof ErrorApi) mostrarErrores(form, error);
    errorPedido.textContent = error.code === "stock_insuficiente"
      ? `Stock insuficiente para reservar: ${error.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ")}.`
      : error.message;
    errorPedido.hidden = false;
    if (error.code === "stock_insuficiente") clave = nuevaClave();
  } finally {
    ocupado(boton, false);
    pintarTotal();
  }
});

// ------------------------------------------------------------------ listado y acciones
const lista = document.getElementById("lista");
const cargarLista = cargador(lista);
let pagina = 1;

function cargar() {
  const filtros = Object.fromEntries(new FormData(document.getElementById("filtros")));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/pedidos?${consulta({ ...filtros, pagina, por_pagina: 15 })}`, { signal });
    return [tabla([
      { titulo: "Pedido", celda: (p) => h("button", { type: "button", class: "boton-enlace", text: p.comprobante, onclick: () => verDetalle(p.id) }) },
      { titulo: "Fecha", celda: (p) => fechaHora(p.fecha) },
      { titulo: "Cliente", celda: (p) => p.cliente?.nombre || "—" },
      { titulo: "Válido hasta", celda: (p) => (p.valido_hasta ? p.valido_hasta.split("-").reverse().join("/") : "—") },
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
      { titulo: "Producto", celda: (i) => h("span", {}, i.producto, h("br"), h("span", { class: "ayuda", text: i.sku })) },
      { titulo: "Cantidad", celda: (i) => (i.presentacion ? `${numero(i.presentacion.cantidad)} × ${i.presentacion.nombre} (${numero(i.cantidad)} u.)` : `${numero(i.cantidad)} u.`), numero: true },
      { titulo: "Precio", celda: (i) => dinero(i.precio_unitario), numero: true },
      { titulo: "Subtotal", celda: (i) => dinero(i.subtotal), numero: true },
      ...(abierto ? [{ titulo: "Stock hoy", celda: (i) => numero(i.stock_actual), numero: true }] : []),
    ], p.items),
    h("p", { class: "total-grande", text: `Subtotal ${dinero(p.subtotal)}` }),
    registrar && abierto ? h("div", { class: "acciones" },
      p.estado === "abierto" ? accion("Reservar stock", () => cambiar(p, "reservar", dialogo)) : accion("Liberar reserva", () => cambiar(p, "liberar", dialogo)),
      puede("ventas.registrar") ? accion("Convertir en venta", () => convertir(p, dialogo), "boton-primario") : null,
      accion("Cancelar pedido", () => cancelar(p, dialogo), "boton-peligro")) : null);
}

async function cambiar(p, que, dialogo) {
  try {
    await api("POST", `/api/v1/pedidos/${p.id}/${que}`, { cuerpo: {}, clave: nuevaClave() });
    aviso(que === "reservar" ? "Stock reservado para el pedido." : "Reserva liberada.");
    dialogo.close();
    cargar();
  } catch (error) {
    aviso(error.code === "stock_insuficiente"
      ? `No alcanza el stock: ${error.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ")}.`
      : error.message, "error");
  }
}

function convertir(p, dialogo) {
  dialogo.close();
  const opciones = [...PAGOS, ...(puede("ventas.credito") && p.cliente ? [["cuenta_corriente", "Cuenta corriente"]] : [])];
  abrirFormulario({
    titulo: `Convertir ${p.comprobante} en venta`,
    intro: `Se registra la venta con los precios del presupuesto (${dinero(p.subtotal)}) y se descuenta el stock en este momento.`,
    campos: [
      { nombre: "metodo_pago", etiqueta: "Medio de pago", tipo: "select", opciones, valor: "efectivo" },
      { nombre: "descuento", etiqueta: "Descuento (opcional)", atributos: { inputmode: "decimal" } },
      { nombre: "recalcular", etiqueta: "Usar los precios actuales de la lista (obligatorio si el presupuesto venció)", tipo: "checkbox" },
    ],
    textoBoton: "Registrar venta",
    alGuardar: async (datos, claveIdem) => {
      const mensaje = datos.descuento ? errorImporte(datos.descuento) : null;
      if (mensaje) throw Object.assign(new Error(mensaje), { campos: { descuento: [mensaje] } });
      const descuento = datos.descuento ? aCentavos(datos.descuento) : 0n;
      const cuerpo = { metodo_pago: datos.metodo_pago, recalcular: datos.recalcular };
      if (descuento) cuerpo.descuento = aTexto(descuento);
      // Con los precios del presupuesto el total se conoce: el servidor confirma que no cambió.
      if (!datos.recalcular) cuerpo.total_esperado = aTexto(aCentavos(p.subtotal) - descuento);
      try {
        const { data } = await api("POST", `/api/v1/pedidos/${p.id}/convertir`, { cuerpo, clave: claveIdem });
        aviso(`Venta ${data.venta.comprobante} registrada por ${dinero(data.venta.total)}.`);
        cargar();
      } catch (error) {
        if (error.code === "presupuesto_vencido") {
          error.message = "El presupuesto venció: marcá \"Usar los precios actuales\" para registrar la venta.";
        } else if (error.code === "stock_insuficiente") {
          error.message = `Stock insuficiente: ${error.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ")}.`;
        }
        throw error;
      }
    },
  });
}

function cancelar(p, dialogo) {
  dialogo.close();
  abrirFormulario({
    titulo: `Cancelar ${p.comprobante}`,
    intro: "El pedido queda cancelado en el historial y, si tenía reserva, el stock vuelve a estar disponible.",
    campos: [{ nombre: "motivo", etiqueta: "Motivo", tipo: "textarea", requerido: true, atributos: { maxlength: 255 } }],
    textoBoton: "Cancelar pedido",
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
}
cargar();
