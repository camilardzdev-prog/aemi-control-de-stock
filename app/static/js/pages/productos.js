import { api, ErrorApi, nuevaClave } from "../core/api.js";
import { atributosTexto, consulta, dinero, h, insignia, mostrarErrores, numero, paginacion, puede, tabla } from "../core/formato.js";
import { aCentavos, aTexto, errorImporte } from "../core/decimal.js";
import { categorias } from "../core/cache.js";
import { cargador } from "../core/carga.js";
import { aviso, esperar, ocupado } from "../core/ui.js";

// "1.500,50" -> "1500.50" exacto; si no es un importe válido se envía tal cual y el servidor lo informa.
const importeTexto = (texto) => {
  const centavos = aCentavos(texto);
  return centavos === null ? texto : aTexto(centavos);
};

// Muestra al instante si un precio es inválido o supera el máximo que acepta el sistema.
function validarPrecio(input) {
  const mensaje = errorImporte(input.value, { obligatorio: true });
  const error = input.parentElement.querySelector(".campo-error");
  input.toggleAttribute("aria-invalid", Boolean(mensaje));
  if (error) { error.textContent = mensaje || ""; error.hidden = !mensaje; }
  return !mensaje;
}

const filtros = document.getElementById("filtros");
const lista = document.getElementById("lista");
const dialogo = document.getElementById("dialogo-producto");
const form = document.getElementById("form-producto");
const contenedorVariantes = document.getElementById("variantes");
const conVariantes = document.getElementById("p-variantes");
const botonAgregar = document.getElementById("agregar-variante");
const dialogoDetalle = document.getElementById("dialogo-detalle");
let pagina = 1;
let clave = null;
const cargarLista = cargador(lista);

for (const d of [dialogo, dialogoDetalle]) d.querySelectorAll("[data-cerrar]").forEach((b) => b.addEventListener("click", () => d.close()));

async function cargarCategorias() {
  const data = await categorias(); // en caché por sesión: no se pide en cada página
  for (const select of [document.getElementById("f-categoria"), document.getElementById("p-categoria")]) {
    for (const c of data) select.append(h("option", { value: c.id, text: c.nombre }));
  }
}

function cargar() {
  const datos = Object.fromEntries(new FormData(filtros));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/productos?${consulta({ ...datos, pagina, por_pagina: 20 })}`, { signal });
    return [
      tabla(
        [
          { titulo: "Producto", celda: (p) => h("button", { type: "button", class: "boton-enlace", text: p.nombre, onclick: () => verDetalle(p.id) }) },
          { titulo: "Categoría", celda: (p) => p.categoria?.nombre || "—" },
          { titulo: "Variantes", celda: (p) => numero(p.cantidad_variantes), numero: true },
          { titulo: "Stock", celda: (p) => numero(p.stock_total), numero: true },
          { titulo: "Precio", celda: (p) => (p.precio_venta_min === p.precio_venta_max ? dinero(p.precio_venta_min) : `${dinero(p.precio_venta_min)} – ${dinero(p.precio_venta_max)}`), numero: true },
          { titulo: "Alertas", celda: (p) => (p.variantes_agotadas ? insignia("agotado") : p.variantes_stock_bajo ? insignia("bajo") : insignia("normal")) },
          ...(puede("productos.editar")
            ? [{ titulo: "Acciones", celda: (p) => h("button", { type: "button", class: "boton boton-secundario boton-chico", text: p.activo ? "Desactivar" : "Activar", onclick: () => cambiarActivo(p) }) }]
            : []),
        ],
        r.data,
        { vacio: "No hay productos que coincidan con los filtros.", clave: (p) => p.id },
      ),
      paginacion(r.meta, (n) => { pagina = n; cargar(); }),
    ];
  });
}

async function cambiarActivo(producto) {
  const accion = producto.activo ? "desactivar" : "activar";
  if (!confirm(`¿Querés ${accion} "${producto.nombre}"? ${producto.activo ? "No se borra: conserva todo su historial." : ""}`)) return;
  try {
    await api("PATCH", `/api/v1/productos/${producto.id}`, { cuerpo: { activo: !producto.activo }, clave: nuevaClave() });
    aviso(`Producto ${producto.activo ? "desactivado" : "activado"}.`);
    cargar();
  } catch (error) {
    aviso(error.message, "error");
  }
}

async function verDetalle(id) {
  let p;
  try {
    ({ data: p } = await api("GET", `/api/v1/productos/${id}`));
  } catch (error) {
    aviso(error.message, "error");
    return;
  }
  document.getElementById("t-detalle").textContent = p.nombre;
  const columnas = [
    { titulo: "SKU", celda: (v) => v.sku },
    { titulo: "Atributos", celda: (v) => atributosTexto(v.atributos) || "—" },
    { titulo: "Stock", celda: (v) => numero(v.stock_actual), numero: true },
    { titulo: "Mínimo", celda: (v) => numero(v.stock_minimo), numero: true },
    { titulo: "Estado", celda: (v) => insignia(v.estado_stock) },
    { titulo: "Precio", celda: (v) => dinero(v.precio_venta), numero: true },
  ];
  if (p.variantes.some((v) => "precio_compra" in v)) {
    columnas.push({ titulo: "Costo", celda: (v) => dinero(v.precio_compra), numero: true });
    columnas.push({ titulo: "Margen", celda: (v) => (v.margen_porcentaje === null ? "—" : `${v.margen_porcentaje}%`), numero: true });
  }
  document.getElementById("detalle").replaceChildren(
    h("p", { class: "ayuda", text: [p.categoria?.nombre, p.activo ? "Activo" : "Desactivado", `Stock total: ${p.stock_total}`].filter(Boolean).join(" · ") }),
    p.descripcion ? h("p", { text: p.descripcion }) : null,
    tabla(columnas, p.variantes),
  );
  dialogoDetalle.showModal();
}

// ------------------------------------------------------------------ alta
function filaVariante() {
  const i = contenedorVariantes.children.length;
  const campo = (nombre, etiqueta, atributos = {}) => {
    const id = `v${i}-${nombre}`;
    return h("div", { class: "campo" }, h("label", { for: id, text: etiqueta }),
      h("input", { id, name: nombre, ...atributos }), h("p", { class: "campo-error", "data-error": `variantes.${i}.${nombre}`, hidden: true }));
  };
  const fila = h("fieldset", { class: "tarjeta variante" },
    h("legend", { class: "ayuda", text: `Variante ${i + 1}` }),
    h("div", { class: "fila-form" },
      campo("sku", "SKU", { required: true, maxlength: 64 }),
      campo("atributos", "Atributos", { placeholder: "talle=M; color=Negro", class: "solo-variantes" }),
      campo("codigo_barras", "Código de barras", { maxlength: 64 }),
    ),
    h("div", { class: "fila-form" },
      campo("precio_compra", "Precio de compra", { inputmode: "decimal", required: true, oninput: (e) => validarPrecio(e.target) }),
      campo("precio_venta", "Precio de venta", { inputmode: "decimal", required: true, oninput: (e) => validarPrecio(e.target) }),
      campo("stock_minimo", "Stock mínimo", { inputmode: "numeric", value: "0" }),
      campo("stock_inicial", "Stock inicial", { inputmode: "numeric", value: "0" }),
    ),
    i > 0 ? h("button", { type: "button", class: "boton boton-peligro boton-chico", text: "Quitar variante", onclick: () => fila.remove() }) : null,
  );
  contenedorVariantes.append(fila);
  actualizarModo();
}

function actualizarModo() {
  botonAgregar.hidden = !conVariantes.checked;
  contenedorVariantes.querySelectorAll(".solo-variantes").forEach((e) => { e.closest(".campo").hidden = !conVariantes.checked; });
  if (!conVariantes.checked) [...contenedorVariantes.children].slice(1).forEach((f) => f.remove());
}

function atributosDesdeTexto(texto) {
  const resultado = {};
  for (const parte of texto.split(";")) {
    const [k, ...v] = parte.split("=");
    if (k.trim() && v.join("=").trim()) resultado[k.trim()] = v.join("=").trim();
  }
  return Object.keys(resultado).length ? resultado : null;
}

function armarCuerpo() {
  const datos = new FormData(form);
  return {
    nombre: datos.get("nombre"),
    descripcion: datos.get("descripcion") || null,
    categoria_id: datos.get("categoria_id") ? Number(datos.get("categoria_id")) : null,
    tiene_variantes: conVariantes.checked,
    variantes: [...contenedorVariantes.children].map((fila) => {
      const valor = (n) => fila.querySelector(`[name="${n}"]`).value.trim();
      const entero = (n) => (/^\d+$/.test(valor(n)) ? Number(valor(n)) : valor(n));
      return {
        sku: valor("sku"),
        codigo_barras: valor("codigo_barras") || null,
        atributos: conVariantes.checked ? atributosDesdeTexto(valor("atributos")) : null,
        precio_compra: importeTexto(valor("precio_compra")),
        precio_venta: importeTexto(valor("precio_venta")),
        stock_minimo: entero("stock_minimo"),
        stock_inicial: entero("stock_inicial"),
      };
    }),
  };
}

function abrirAlta() {
  form.reset();
  contenedorVariantes.replaceChildren();
  filaVariante();
  document.getElementById("error-producto").hidden = true;
  clave = nuevaClave(); // una clave por intención: los reintentos no duplican
  dialogo.showModal();
  document.getElementById("p-nombre").focus();
}

function aplanarErrores(campos) {
  const plano = { ...campos };
  const porVariante = campos.variantes;
  if (porVariante && typeof porVariante === "object" && !Array.isArray(porVariante)) {
    delete plano.variantes;
    for (const [i, errores] of Object.entries(porVariante)) for (const [c, m] of Object.entries(errores)) plano[`variantes.${i}.${c}`] = m;
  }
  return plano;
}

form.addEventListener("submit", async (evento) => {
  evento.preventDefault();
  const precios = [...form.querySelectorAll('[name="precio_compra"], [name="precio_venta"]')];
  const invalidos = precios.filter((input) => !validarPrecio(input));
  if (invalidos.length) {
    invalidos[0].focus(); // el aviso ya está junto al campo; no se envía nada
    return;
  }
  const boton = form.querySelector("[type=submit]");
  ocupado(boton, true, "Guardando…");
  try {
    await api("POST", "/api/v1/productos", { cuerpo: armarCuerpo(), clave });
    dialogo.close();
    aviso("Producto creado.");
    cargar();
  } catch (error) {
    if (error instanceof ErrorApi && error.campos) mostrarErrores(form, { campos: aplanarErrores(error.campos) });
    const general = document.getElementById("error-producto");
    general.textContent = error.message;
    general.hidden = false;
  } finally {
    ocupado(boton, false);
  }
});

conVariantes.addEventListener("change", actualizarModo);
botonAgregar.addEventListener("click", filaVariante);
const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
filtros.addEventListener("input", filtrar);
filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });

if (puede("productos.editar")) {
  const boton = document.getElementById("nuevo-producto");
  boton.hidden = false;
  boton.addEventListener("click", abrirAlta);
}
cargarCategorias().catch(() => {});
cargar();
