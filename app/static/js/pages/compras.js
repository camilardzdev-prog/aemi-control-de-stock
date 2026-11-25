// Compras: registro (compras.registrar), historial con detalle (compras.ver) y anulación
// (compras.anular). Quien registra sin compras.ver carga costos pero no ve históricos.
import { api, ErrorApi, nuevaClave } from "../core/api.js";
import { cargador } from "../core/carga.js";
import { aCentavos, aTexto, errorImporte, excedeMaximo, lineaCentavos, MENSAJE_MAXIMO, sumarCentavos } from "../core/decimal.js";
import { abrirDetalle, abrirFormulario, datosDefinicion } from "../core/dialogo.js";
import { atributosTexto, consulta, dinero, fechaHora, h, insignia, mostrarErrores, paginacion, puede, reemplazarFila, tabla, tablaViva } from "../core/formato.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, esperar, ocupado } from "../core/ui.js";

const items = new Map(); // variante_id -> {variante, producto, cantidad, costo}
let clave = nuevaClave();
let pagina = 1;
let vistaItems = null;
const form = document.getElementById("form-compra");
const errorCompra = document.getElementById("error-compra");

async function cargarProveedores() {
  const { data } = await api("GET", "/api/v1/proveedores?activo=1&por_pagina=100&orden=nombre");
  for (const id of ["c-proveedor", "f-proveedor"]) {
    const select = document.getElementById(id);
    for (const p of data) select.append(h("option", { value: p.id, text: p.nombre_comercial }));
  }
}

// ------------------------------------------------------------------ registro
function totalCentavos() {
  return sumarCentavos([...items.values()].map((f) => lineaCentavos(f.costo, f.cantidad) ?? 0n));
}

function actualizarTotal() {
  const total = totalCentavos();
  const excedido = excedeMaximo(total);
  const invalidos = [...items.values()].some((f) => errorImporte(f.costo, { obligatorio: true }));
  const errorTotal = document.getElementById("error-total");
  errorTotal.textContent = excedido ? MENSAJE_MAXIMO : "";
  errorTotal.hidden = !excedido;
  document.getElementById("total").textContent = excedido ? "—" : dinero(total);
  document.getElementById("registrar").disabled = items.size === 0 || excedido || invalidos;
}

function campoCosto(f) {
  const id = `costo-${f.variante.id}`;
  const error = h("p", { class: "campo-error", id: `${id}-error`, hidden: true });
  const entrada = h("input", { id, inputmode: "decimal", value: f.costo, class: "importe", "aria-label": `Costo unitario de ${f.producto.nombre}`, "aria-describedby": `${id}-error`,
    oninput: (e) => {
      f.costo = e.target.value;
      const mensaje = errorImporte(f.costo, { obligatorio: true });
      e.target.toggleAttribute("aria-invalid", Boolean(mensaje));
      error.textContent = mensaje || "";
      error.hidden = !mensaje;
      actualizarTotal();
    } });
  return h("div", {}, entrada, error);
}

function prepararItems() {
  vistaItems = tablaViva(document.getElementById("items"), [
    { titulo: "Producto", celda: (f) => h("span", {}, f.producto.nombre, h("br"), h("span", { class: "ayuda", text: [f.variante.sku, atributosTexto(f.variante.atributos)].filter(Boolean).join(" · ") })) },
    { titulo: "Cantidad", celda: (f) => h("input", { type: "number", min: 1, value: f.cantidad, class: "cantidad", "aria-label": `Cantidad de ${f.producto.nombre}`,
      oninput: (e) => { f.cantidad = Math.max(1, Math.trunc(Number(e.target.value)) || 1); actualizarTotal(); } }), numero: true },
    { titulo: "Costo unitario", celda: campoCosto, numero: true },
    { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", text: "✕", "aria-label": `Quitar ${f.producto.nombre}`, onclick: () => { items.delete(f.variante.id); vistaItems.quitar(f.variante.id); actualizarTotal(); } }) },
  ], { clave: (f) => f.variante.id, vacio: "Buscá los productos que llegaron." });
  actualizarTotal();
}

function agregar(variante, producto) {
  const actual = items.get(variante.id);
  if (actual) {
    actual.cantidad += 1;
    const entrada = vistaItems.fila(variante.id)?.querySelector("input.cantidad");
    if (entrada) entrada.value = actual.cantidad;
  } else {
    // Solo quien puede ver costos recibe el precio de compra vigente como sugerencia.
    const fila = { variante, producto, cantidad: 1, costo: variante.precio_compra ? String(variante.precio_compra).replace(".", ",") : "" };
    items.set(variante.id, fila);
    vistaItems.poner(fila);
    vistaItems.fila(variante.id)?.querySelector("input.importe")?.focus();
  }
  actualizarTotal();
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  errorCompra.hidden = true;
  const boton = document.getElementById("registrar");
  const cuerpo = {
    proveedor_id: Number(form.proveedor_id.value) || null,
    nro_comprobante: form.nro_comprobante.value.trim() || null,
    notas: form.notas.value.trim() || null,
    actualizar_costos: Boolean(form.actualizar_costos?.checked),
    items: [...items.values()].map((f) => ({ variante_id: f.variante.id, cantidad: f.cantidad, costo_unitario: aTexto(aCentavos(f.costo) ?? 0n) })),
  };
  ocupado(boton, true, "Registrando…");
  try {
    const { data } = await api("POST", "/api/v1/compras", { cuerpo, clave });
    aviso(`Compra ${data.comprobante_interno} registrada: entraron ${data.items.length ?? data.items} producto(s).`);
    items.clear(); vistaItems.vaciar(); form.reset(); clave = nuevaClave();
    if (puede("compras.ver")) cargar();
  } catch (error) {
    if (error instanceof ErrorApi) mostrarErrores(form, error);
    errorCompra.textContent = error.message;
    errorCompra.hidden = false;
  } finally {
    ocupado(boton, false);
    actualizarTotal();
  }
});

// ------------------------------------------------------------------ historial
const lista = document.getElementById("lista");
const cargarLista = cargador(lista);
const claveCompra = (c) => c.id;
const anular = puede("compras.anular");
const COLUMNAS = [
  { titulo: "Compra", celda: (c) => h("button", { type: "button", class: "boton-enlace", text: `C-${String(c.numero).padStart(8, "0")}`, onclick: () => verDetalle(c.id) }) },
  { titulo: "Fecha", celda: (c) => fechaHora(c.fecha) },
  { titulo: "Proveedor", celda: (c) => c.proveedor.nombre_comercial },
  { titulo: "Factura", celda: (c) => c.nro_comprobante || "—" },
  { titulo: "Ítems", celda: (c) => (Array.isArray(c.items) ? c.items.length : c.items), numero: true },
  { titulo: "Total", celda: (c) => dinero(c.total), numero: true },
  { titulo: "Estado", celda: (c) => insignia(c.estado) },
  ...(anular ? [{ titulo: "", celda: (c) => (c.estado === "confirmada"
    ? h("button", { type: "button", class: "boton boton-peligro boton-chico", text: "Anular", "aria-label": `Anular compra ${c.numero}`, onclick: () => anularCompra(c) })
    : "") }] : []),
];

function cargar() {
  const filtros = Object.fromEntries(new FormData(document.getElementById("filtros")));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/compras?${consulta({ ...filtros, pagina, por_pagina: 15 })}`, { signal });
    return [tabla(COLUMNAS, r.data, { vacio: "No hay compras con esos filtros.", clave: claveCompra }), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

async function verDetalle(id) {
  try {
    const { data: c } = await api("GET", `/api/v1/compras/${id}`);
    abrirDetalle(`Compra ${c.comprobante_interno}`,
      datosDefinicion([
        ["Proveedor", c.proveedor.nombre_comercial], ["Fecha", fechaHora(c.fecha)], ["Factura o remito", c.nro_comprobante],
        ["Registró", c.usuario.nombre], ["Estado", c.estado === "anulada" ? `Anulada: ${c.anulacion?.motivo || ""}` : "Confirmada"], ["Notas", c.notas],
      ]),
      tabla([
        { titulo: "Producto", celda: (i) => h("span", {}, i.producto, h("br"), h("span", { class: "ayuda", text: i.sku })) },
        { titulo: "Cantidad", celda: (i) => i.cantidad, numero: true },
        { titulo: "Costo unitario", celda: (i) => dinero(i.costo_unitario), numero: true },
        { titulo: "Subtotal", celda: (i) => dinero(i.subtotal), numero: true },
      ], c.items),
      h("p", { class: "total-grande", text: `Total ${dinero(c.total)}` }));
  } catch (error) {
    aviso(error.message, "error");
  }
}

function anularCompra(compra) {
  abrirFormulario({
    titulo: `Anular compra C-${String(compra.numero).padStart(8, "0")}`,
    intro: "Se devuelve al proveedor todo lo que entró con esta compra (queda registrado como movimiento). Si parte ya se vendió o se ajustó, no se puede anular.",
    campos: [{ nombre: "motivo", etiqueta: "Motivo", tipo: "textarea", requerido: true, atributos: { maxlength: 255 } }],
    textoBoton: "Anular compra",
    peligro: true,
    alGuardar: async (datos, claveIdem) => {
      try {
        const { data } = await api("POST", `/api/v1/compras/${compra.id}/anular`, { cuerpo: { motivo: datos.motivo }, clave: claveIdem });
        const filtroEstado = document.getElementById("f-estado").value;
        const fila = { ...compra, estado: data.estado };
        if (filtroEstado || !reemplazarFila(lista, COLUMNAS, fila, claveCompra)) cargar();
        aviso(`Compra ${data.comprobante_interno} anulada: el stock volvió al proveedor.`);
      } catch (error) {
        if (error.code === "stock_insuficiente") {
          error.message = `${error.message} ${error.details.items.map((i) => `${i.sku}: entraron ${i.comprado}, quedan ${i.disponible}`).join("; ")}.`;
        }
        throw error;
      }
    },
  });
}

// ------------------------------------------------------------------ arranque
if (puede("compras.registrar")) {
  document.getElementById("bloque-nueva").hidden = false;
  if (puede("productos.editar")) document.getElementById("bloque-costos").hidden = false;
  else document.getElementById("bloque-costos").remove();
  selectorVariantes(document.getElementById("buscador"), agregar, { etiqueta: "Buscar producto que llegó" });
  prepararItems();
}
if (puede("compras.ver")) {
  document.getElementById("bloque-historial").hidden = false;
  const filtros = document.getElementById("filtros");
  const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
  filtros.addEventListener("input", filtrar);
  filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
  cargar();
}
cargarProveedores().catch((error) => aviso(error.message, "error"));
