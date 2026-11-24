import { api, ErrorApi, nuevaClave } from "../core/api.js";
import { atributosTexto, consulta, fechaHora, h, mostrarErrores, paginacion, puede, tabla } from "../core/formato.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, ocupado } from "../core/ui.js";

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
let clave = nuevaClave();
let pagina = 1;
const form = document.getElementById("form-mov");
const errorMov = document.getElementById("error-mov");

function dibujarItems() {
  document.getElementById("items").replaceChildren(tabla(
    [
      { titulo: "Producto", celda: (f) => h("span", {}, f.producto.nombre, h("br"), h("span", { class: "ayuda", text: [f.variante.sku, atributosTexto(f.variante.atributos), `stock ${f.variante.stock_actual}`].filter(Boolean).join(" · ") })) },
      { titulo: "Cantidad", celda: (f) => h("input", { type: "number", min: 1, value: f.cantidad, "aria-label": `Cantidad de ${f.producto.nombre}`, oninput: (e) => { f.cantidad = Math.max(1, Number(e.target.value) || 1); } }), numero: true },
      { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", text: "✕", "aria-label": `Quitar ${f.producto.nombre}`, onclick: () => { items.delete(f.variante.id); dibujarItems(); } }) },
    ],
    [...items.values()],
    { vacio: "Buscá los productos del movimiento." },
  ));
  document.getElementById("registrar").disabled = items.size === 0;
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  errorMov.hidden = true;
  const boton = document.getElementById("registrar");
  ocupado(boton, true, "Registrando…");
  try {
    const cuerpo = { tipo: form.tipo.value, motivo: form.motivo.value.trim(), items: [...items.values()].map((f) => ({ variante_id: f.variante.id, cantidad: f.cantidad })) };
    const { data } = await api("POST", "/api/v1/movimientos", { cuerpo, clave });
    aviso(`Movimiento registrado (${data.movimientos.length} producto/s).`);
    items.clear(); form.motivo.value = ""; clave = nuevaClave();
    dibujarItems();
    if (puede("movimientos.ver")) cargar();
  } catch (error) {
    if (error instanceof ErrorApi) mostrarErrores(form, error);
    errorMov.textContent = error.code === "stock_insuficiente"
      ? "Stock insuficiente: " + error.details.items.map((i) => `${i.sku} (disponible ${i.disponible})`).join(", ")
      : error.message;
    errorMov.hidden = false;
    if (error.code === "stock_insuficiente") clave = nuevaClave();
  } finally {
    ocupado(boton, false);
    document.getElementById("registrar").disabled = items.size === 0;
  }
});

async function cargar() {
  const lista = document.getElementById("lista");
  const filtros = Object.fromEntries(new FormData(document.getElementById("filtros")));
  try {
    const r = await api("GET", `/api/v1/movimientos?${consulta({ ...filtros, pagina, por_pagina: 20 })}`);
    lista.replaceChildren(tabla(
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
    ), paginacion(r.meta, (n) => { pagina = n; cargar(); }));
  } catch (error) {
    lista.replaceChildren(h("p", { class: "campo-error", text: error.message }));
  }
}

const permitidos = TIPOS.filter(([, , permiso]) => puede(permiso));
if (permitidos.length) {
  document.getElementById("bloque-registrar").hidden = false;
  for (const [valor, texto] of permitidos) form.tipo.append(h("option", { value: valor, text: texto }));
  selectorVariantes(document.getElementById("buscador"), (variante, producto) => {
    const actual = items.get(variante.id);
    if (actual) actual.cantidad += 1; else items.set(variante.id, { variante, producto, cantidad: 1 });
    dibujarItems();
  });
  dibujarItems();
}
if (puede("movimientos.ver")) {
  document.getElementById("bloque-historial").hidden = false;
  const tipo = document.getElementById("f-tipo");
  for (const [valor, texto] of TODOS) tipo.append(h("option", { value: valor, text: texto }));
  const filtros = document.getElementById("filtros");
  let temporizador;
  filtros.addEventListener("input", () => { clearTimeout(temporizador); temporizador = setTimeout(() => { pagina = 1; cargar(); }, 300); });
  filtros.addEventListener("submit", (e) => e.preventDefault());
  cargar();
}
