import { api } from "../core/api.js";
import { atributosTexto, consulta, fechaHora, h, paginacion, puede, tabla, tablaViva } from "../core/formato.js";
import { cargador } from "../core/carga.js";
import { crearEnvio } from "../core/intenciones.js";
import { agregarAlCarrito, avisarReservas, borradorDeCarga, campoCantidad, conCantidadInvalida } from "../core/mayorista.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, esperar } from "../core/ui.js";

const TIPOS = [
  ["entrada_compra", "Entrada por compra", "compras.registrar"],
  ["ajuste_positivo", "Ajuste positivo", "stock.ajustar"],
  ["ajuste_negativo", "Ajuste negativo", "stock.ajustar"],
  ["perdida", "Pérdida", "stock.ajustar"],
  ["danado", "Producto dañado", "stock.ajustar"],
  ["devolucion_cliente", "Devolución de cliente", "stock.ajustar"],
  ["devolucion_proveedor", "Devolución a proveedor", "stock.ajustar"],
];
const TODOS = [["stock_inicial", "Stock inicial"], ["salida_venta", "Salida por venta"], ["anulacion_venta", "Anulación de venta"], ...TIPOS];

const items = new Map();
let pagina = 1;
const form = document.getElementById("form-mov");
const errorMov = document.getElementById("error-mov");

// Los ítems se actualizan de a una fila (ver tablaViva en core/formato.js).
let vistaItems = null;
function celdaCantidad(f) {
  const { entrada, error } = campoCantidad(f, f.producto.nombre, { valor: f.cantidad, alEscribir: (n) => { f.cantidad = n; }, alCambiar: () => {} });
  return h("div", {}, entrada, error);
}
function prepararItems() {
  vistaItems = tablaViva(document.getElementById("items"), [
    { titulo: "Producto", celda: (f) => h("span", {}, f.producto.nombre, h("br"), h("span", { class: "ayuda", text: [f.variante.sku, atributosTexto(f.variante.atributos), `stock ${f.variante.stock_actual}`].filter(Boolean).join(" · ") })) },
    { titulo: "Cantidad", celda: celdaCantidad, numero: true },
    { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", text: "✕", "aria-label": `Quitar ${f.producto.nombre}`, onclick: () => { items.delete(f.variante.id); vistaItems.quitar(f.variante.id); actualizarBoton(); } }) },
  ], { clave: (f) => f.variante.id, vacio: "Buscá los productos del movimiento." });
  actualizarBoton();
}

function actualizarBoton() {
  document.getElementById("registrar").disabled = envio.bloqueado() || items.size === 0;
}

const envio = crearEnvio({
  form,
  bloque: document.getElementById("bloque-registrar"),
  boton: document.getElementById("registrar"),
  cajaError: errorMov,
  describir: (data) => `La carga anterior (${data.movimientos.length} producto/s)`,
  hayCarga: () => items.size > 0,
  vaciar: () => { items.clear(); vistaItems.vaciar(); form.motivo.value = ""; },
  alRegistrar: (data) => {
    if (data) aviso(`Movimiento registrado (${data.movimientos.length} producto/s).`);
    avisarReservas(data);
    if (puede("movimientos.ver")) cargar();
  },
  traducir: (error) => (error.code === "stock_insuficiente"
    ? "Stock insuficiente: " + error.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ")
    : null),
  alCambiar: actualizarBoton,
  borrador: borradorDeCarga({ nombre: "movimiento", items, form, vista: () => vistaItems,
    revisar: "Revisalo antes de registrar.", alPoner: actualizarBoton }),
});

form.addEventListener("submit", (e) => {
  e.preventDefault();
  if (envio.bloqueado() || !items.size) return;
  const cantidadMal = conCantidadInvalida(items);
  if (cantidadMal) { document.getElementById(`cantidad-${cantidadMal.variante.id}`).focus(); return; }
  const cuerpo = { tipo: form.tipo.value, motivo: form.motivo.value.trim(), items: [...items.values()].map((f) => ({ variante_id: f.variante.id, cantidad: f.cantidad })) };
  envio.enviar((clave) => api("POST", "/api/v1/movimientos", { cuerpo, clave }));
});

const cargarLista = cargador(document.getElementById("lista"), { filtros: document.getElementById("filtros") });
function cargar() {
  const filtros = Object.fromEntries(new FormData(document.getElementById("filtros")));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/movimientos?${consulta({ ...filtros, pagina, por_pagina: 20 })}`, { signal });
    return [tabla(
      [
        { titulo: "Fecha", celda: (m) => fechaHora(m.fecha) },
        { titulo: "Tipo", celda: (m) => m.tipo_etiqueta },
        { titulo: "Producto", celda: (m) => h("span", {}, m.producto.nombre, h("br"), h("span", { class: "ayuda", text: m.variante.sku })) },
        { titulo: "Cant.", celda: (m) => (m.cantidad_con_signo > 0 ? "+" : "") + m.cantidad_con_signo, numero: true },
        { titulo: "Stock", celda: (m) => `${m.stock_anterior} → ${m.stock_posterior}`, numero: true },
        { titulo: "Motivo", celda: (m) => m.motivo },
        { titulo: "Usuario", celda: (m) => m.usuario.nombre },
      ],
      r.data,
      { vacio: "No hay movimientos en ese período." },
    ), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

const permitidos = TIPOS.filter(([, , permiso]) => puede(permiso));
if (permitidos.length) {
  document.getElementById("bloque-registrar").hidden = false;
  for (const [valor, texto] of permitidos) form.tipo.append(h("option", { value: valor, text: texto }));
  selectorVariantes(document.getElementById("buscador"), (variante, producto) => {
    if (envio.enviando()) return;
    // Se registra siempre en unidades: el código de un bulto suma las que trae.
    const fila = agregarAlCarrito(items, variante, producto);
    vistaItems.poner(Object.assign(fila, { presentacion: null, cantidadPresentacion: null }));
    actualizarBoton();
  });
  prepararItems();
  envio.recuperar();
}
if (puede("movimientos.ver")) {
  document.getElementById("bloque-historial").hidden = false;
  const tipo = document.getElementById("f-tipo");
  for (const [valor, texto] of TODOS) tipo.append(h("option", { value: valor, text: texto }));
  const filtros = document.getElementById("filtros");
  const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
  filtros.addEventListener("input", filtrar);
  filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
  cargar();
}
