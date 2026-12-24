// Compras: registro (compras.registrar), historial con detalle (compras.ver) y anulación
// (compras.anular). Quien registra sin compras.ver carga costos pero no ve históricos.
import { api } from "../core/api.js";
import { cargador, cargarOpciones, compartir } from "../core/carga.js";
import { aCentavos, aTexto, errorImporte, excedeMaximo, lineaCentavos, MENSAJE_MAXIMO, sumarCentavos } from "../core/decimal.js";
import { abrirDetalle, abrirFormulario, datosDefinicion } from "../core/dialogo.js";
import { consulta, dinero, fechaHora, h, insignia, paginacion, puede, reemplazarFila, tabla, tablaViva } from "../core/formato.js";
import { crearEnvio } from "../core/intenciones.js";
import { agregarAlCarrito, avisarReservas, borradorDeCarga, celdaProducto, celdaSubtotal, conCantidadInvalida, controlCantidad, itemDe, resumirCarga } from "../core/mayorista.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, esperar } from "../core/ui.js";

const items = new Map(); // variante_id -> {variante, producto, cantidad, costo}
let pagina = 1;
let vistaItems = null;
const form = document.getElementById("form-compra");
const errorCompra = document.getElementById("error-compra");

function cargarProveedores() {
  const pedido = compartir(() => api("GET", "/api/v1/proveedores?activo=1&por_pagina=100&orden=nombre"));
  const opciones = async () => (await pedido()).data.map((p) => [p.id, p.nombre_comercial]);
  const [listos] = ["c-proveedor", "f-proveedor"].map((id) => cargarOpciones(document.getElementById(id), opciones));
  return listos;
}

// ------------------------------------------------------------------ registro
const lineaCompra = (f) => lineaCentavos(f.costo, f.cantidad) ?? 0n;
const subtotalDe = (f) => (f.errorCantidad ? "—" : dinero(lineaCompra(f)));
const totalCentavos = () => sumarCentavos([...items.values()].map(lineaCompra));

let pendiente = null; // dónde está lo que falta corregir para poder registrar

function actualizarTotal() {
  const total = totalCentavos();
  for (const f of items.values()) {
    vistaItems.fila(f.variante.id)?.querySelector(".subtotal-linea").replaceChildren(subtotalDe(f));
  }
  const cantidadMal = conCantidadInvalida(items);
  const excedido = !cantidadMal && excedeMaximo(total);
  const sinCosto = [...items.values()].find((f) => errorImporte(f.costo, { obligatorio: true }));
  const errorTotal = document.getElementById("error-total");
  errorTotal.textContent = excedido ? MENSAJE_MAXIMO : "";
  errorTotal.hidden = !excedido;
  document.getElementById("total").textContent = excedido || cantidadMal ? "—" : dinero(total);
  resumirCarga(items.size);
  pendiente = cantidadMal ? `#cantidad-${cantidadMal.variante.id}` : excedido ? "#items .cantidad" : sinCosto ? `#costo-${sinCosto.variante.id}` : null;
  document.getElementById("registrar").disabled = envio.bloqueado() || !items.size;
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
    { titulo: "Producto", celda: celdaProducto },
    { titulo: "Cantidad", celda: (f) => controlCantidad(f, f.producto.nombre, actualizarTotal), numero: true },
    { titulo: "Costo por unidad", celda: campoCosto, numero: true },
    { titulo: "Subtotal", celda: (f) => celdaSubtotal(subtotalDe(f)), numero: true },
    { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", text: "✕", "aria-label": `Quitar ${f.producto.nombre}`, onclick: () => { items.delete(f.variante.id); vistaItems.quitar(f.variante.id); actualizarTotal(); } }) },
  ], { clave: (f) => f.variante.id, vacio: "Buscá los productos que llegaron." });
  actualizarTotal();
}

function agregar(variante, producto) {
  if (envio.enviando()) return;
  const nueva = !items.has(variante.id);
  // Solo quien puede ver costos recibe el precio de compra vigente como sugerencia.
  const sugerido = variante.precio_compra ? String(variante.precio_compra).replace(".", ",") : "";
  const fila = agregarAlCarrito(items, variante, producto, { costo: sugerido });
  vistaItems.poner(fila); // solo esa fila
  if (nueva) vistaItems.fila(variante.id)?.querySelector("input.importe")?.focus();
  actualizarTotal();
}

const envio = crearEnvio({
  form,
  bloque: document.getElementById("bloque-nueva"),
  boton: document.getElementById("registrar"),
  cajaError: errorCompra,
  describir: (compra) => `La compra ${compra.comprobante_interno}`,
  hayCarga: () => items.size > 0,
  vaciar: () => { items.clear(); vistaItems.vaciar(); form.reset(); },
  alRegistrar: (compra) => {
    if (compra) aviso(`Compra ${compra.comprobante_interno} registrada: entraron ${compra.items.length ?? compra.items} producto(s).`);
    if (puede("compras.ver")) cargar();
  },
  alCambiar: actualizarTotal,
  borrador: borradorDeCarga({ nombre: "compra", items, form, vista: () => vistaItems, extra: ["costo"],
    revisar: "Revisalo antes de registrar.", antes: () => proveedores, alPoner: actualizarTotal }),
});

form.addEventListener("submit", (e) => {
  e.preventDefault();
  if (envio.bloqueado() || !items.size) return;
  if (pendiente) { form.querySelector(pendiente)?.focus(); return; }
  const cuerpo = {
    proveedor_id: Number(form.proveedor_id.value) || null,
    nro_comprobante: form.nro_comprobante.value.trim() || null,
    notas: form.notas.value.trim() || null,
    actualizar_costos: Boolean(form.actualizar_costos?.checked),
    // Costo SIEMPRE por unidad base (aunque se cargue por bulto): subtotal exacto en el servidor.
    items: [...items.values()].map((f) => ({ ...itemDe(f), costo_unitario: aTexto(aCentavos(f.costo) ?? 0n) })),
  };
  envio.enviar((clave) => api("POST", "/api/v1/compras", { cuerpo, clave }));
});

// ------------------------------------------------------------------ historial
const lista = document.getElementById("lista");
const cargarLista = cargador(lista, { filtros: document.getElementById("filtros") });
const claveCompra = (c) => c.id;
const anular = puede("compras.anular");
const COLUMNAS = [
  { titulo: "Compra", celda: (c) => h("button", { type: "button", class: "boton-enlace comprobante", text: `C-${String(c.numero).padStart(8, "0")}`, onclick: () => verDetalle(c.id) }) },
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
    intencion: `anular-compra:${compra.id}`,
    alRecuperar: () => { cargar(); return "La anulación de esta compra"; },
    peligro: true,
    alGuardar: async (datos, claveIdem) => {
      try {
        const { data } = await api("POST", `/api/v1/compras/${compra.id}/anular`, { cuerpo: { motivo: datos.motivo }, clave: claveIdem });
        avisarReservas(data);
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
const proveedores = cargarProveedores();
if (puede("compras.registrar")) {
  document.getElementById("bloque-nueva").hidden = false;
  if (puede("productos.editar")) document.getElementById("bloque-costos").hidden = false;
  else document.getElementById("bloque-costos").remove();
  selectorVariantes(document.getElementById("buscador"), agregar, { etiqueta: "Buscar producto que llegó" });
  prepararItems();
  envio.recuperar();
}
if (puede("compras.ver")) {
  document.getElementById("bloque-historial").hidden = false;
  const filtros = document.getElementById("filtros");
  const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
  filtros.addEventListener("input", filtrar);
  filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
  cargar();
}
