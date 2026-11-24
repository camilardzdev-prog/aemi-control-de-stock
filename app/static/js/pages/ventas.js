import { api, ErrorApi, nuevaClave } from "../core/api.js";
import { atributosTexto, consulta, dinero, fechaHora, h, insignia, mostrarErrores, paginacion, puede, tabla } from "../core/formato.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, ocupado } from "../core/ui.js";

const carrito = new Map(); // variante_id -> {variante, producto, cantidad}
let clave = nuevaClave();
let pagina = 1;
const form = document.getElementById("form-venta");
const errorVenta = document.getElementById("error-venta");

function centavos(valor) {
  return Math.round(Number(String(valor || "0").replace(",", ".")) * 100);
}

function totalEstimado() {
  let subtotal = 0;
  for (const { variante, cantidad } of carrito.values()) subtotal += centavos(variante.precio_venta) * cantidad;
  return { subtotal, total: subtotal - centavos(form.descuento.value) };
}

function dibujarCarrito() {
  const contenedor = document.getElementById("carrito");
  const filas = [...carrito.values()];
  contenedor.replaceChildren(tabla(
    [
      { titulo: "Producto", celda: (f) => h("span", {}, f.producto.nombre, h("br"), h("span", { class: "ayuda", text: [f.variante.sku, atributosTexto(f.variante.atributos)].filter(Boolean).join(" · ") })) },
      { titulo: "Cant.", celda: (f) => h("input", { type: "number", min: 1, max: f.variante.stock_actual, value: f.cantidad, class: "cantidad", "aria-label": `Cantidad de ${f.producto.nombre}`,
          oninput: (e) => { f.cantidad = Math.max(1, Math.min(Number(e.target.value) || 1, f.variante.stock_actual)); actualizarTotal(); } }), numero: true },
      { titulo: "Precio", celda: (f) => dinero(f.variante.precio_venta), numero: true },
      { titulo: "", celda: (f) => h("button", { type: "button", class: "boton-icono", "aria-label": `Quitar ${f.producto.nombre}`, text: "✕", onclick: () => { carrito.delete(f.variante.id); dibujarCarrito(); } }) },
    ],
    filas,
    { vacio: "Buscá productos a la izquierda para agregarlos." },
  ));
  actualizarTotal();
}

function actualizarTotal() {
  const { total } = totalEstimado();
  document.getElementById("total").textContent = dinero(Math.max(total, 0) / 100);
  document.getElementById("confirmar").disabled = carrito.size === 0;
}

function agregar(variante, producto) {
  const actual = carrito.get(variante.id);
  if (actual) actual.cantidad = Math.min(actual.cantidad + 1, variante.stock_actual);
  else carrito.set(variante.id, { variante, producto, cantidad: 1 });
  dibujarCarrito();
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!carrito.size) return;
  const boton = document.getElementById("confirmar");
  errorVenta.hidden = true;
  const { total } = totalEstimado();
  const cuerpo = {
    items: [...carrito.values()].map((f) => ({ variante_id: f.variante.id, cantidad: f.cantidad })),
    metodo_pago: form.metodo_pago.value,
    descuento: form.descuento.value ? form.descuento.value.replace(",", ".") : null,
    cliente_nombre: form.cliente_nombre.value.trim() || null,
    total_esperado: (Math.max(total, 0) / 100).toFixed(2),
  };
  if (cuerpo.descuento === null) delete cuerpo.descuento;
  ocupado(boton, true, "Registrando…");
  try {
    const { data } = await api("POST", "/api/v1/ventas", { cuerpo, clave });
    aviso(`Venta ${data.comprobante} registrada: ${dinero(data.total)}.`);
    carrito.clear();
    form.reset();
    clave = nuevaClave();
    dibujarCarrito();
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
    await api("POST", `/api/v1/ventas/${ventaAnular.id}/anular`, { cuerpo: { motivo: formAnular.motivo.value.trim() }, clave: nuevaClave() });
    dialogoAnular.close();
    aviso(`Venta ${ventaAnular.comprobante} anulada.`);
    cargar();
  } catch (error) {
    mostrarErrores(formAnular, error);
    if (!error.campos || !Object.keys(error.campos).length) aviso(error.message, "error");
  } finally {
    ocupado(boton, false);
  }
});

async function cargar() {
  const lista = document.getElementById("lista");
  const filtros = Object.fromEntries(new FormData(document.getElementById("filtros")));
  try {
    const r = await api("GET", `/api/v1/ventas?${consulta({ ...filtros, pagina, por_pagina: 15 })}`);
    lista.replaceChildren(tabla(
      [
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
      ],
      r.data,
      { vacio: "No hay ventas con esos filtros." },
    ), paginacion(r.meta, (n) => { pagina = n; cargar(); }));
  } catch (error) {
    lista.replaceChildren(h("p", { class: "campo-error", text: error.message }));
  }
}

document.getElementById("filtros").addEventListener("change", () => { pagina = 1; cargar(); });

if (puede("ventas.registrar")) {
  document.getElementById("bloque-nueva").hidden = false;
  selectorVariantes(document.getElementById("buscador"), agregar, { soloConStock: true });
  dibujarCarrito();
}
if (puede("ventas.ver")) cargar();
