import { api, ErrorApi, nuevaClave, subir } from "../core/api.js";
import { abrirDetalle, abrirFormulario } from "../core/dialogo.js";
import { atributosTexto, consulta, dinero, h, insignia, mostrarErrores, numero, paginacion, puede, tabla } from "../core/formato.js";
import { aCentavos, aTexto, errorImporte } from "../core/decimal.js";
import { categorias } from "../core/cache.js";
import { cargador, cargarOpciones } from "../core/carga.js";
import { conIntencion } from "../core/intenciones.js";
import { aviso, confirmarSinCargo, esperar, ocupado } from "../core/ui.js";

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
const cargarLista = cargador(lista, { filtros });

for (const d of [dialogo, dialogoDetalle]) d.querySelectorAll("[data-cerrar]").forEach((b) => b.addEventListener("click", () => d.close()));

function cargarCategorias() {
  const opciones = async () => (await categorias()).map((c) => [c.id, c.nombre]); // un solo pedido, en caché por sesión
  for (const id of ["f-categoria", "p-categoria"]) cargarOpciones(document.getElementById(id), opciones);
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
            ? [{ titulo: "Acciones", celda: (p) => h("button", { type: "button", class: "boton-enlace accion-discreta", "aria-label": `${p.activo ? "Desactivar" : "Activar"} ${p.nombre}`, text: p.activo ? "Desactivar" : "Activar", onclick: () => cambiarActivo(p) }) }]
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
    await conIntencion(`producto:${producto.id}:${accion}`, (clave) => api("PATCH", `/api/v1/productos/${producto.id}`, { cuerpo: { activo: !producto.activo }, clave }));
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
  const editable = puede("productos.editar");
  columnas.push({ titulo: "", celda: (v) => h("div", { class: "acciones" },
    editable ? h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Editar",
      "aria-label": `Editar variante ${v.sku}`, onclick: () => editarVariante(p, v) }) : null,
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Bultos",
      "aria-label": `Presentaciones de ${v.sku}`, onclick: () => verPresentaciones(p, v) })) });
  // h() ignora los null, pero replaceChildren los escribiría como texto: se filtran.
  document.getElementById("detalle").replaceChildren(...[
    p.imagen_url ? h("img", { class: "imagen-producto", src: p.imagen_url, alt: `Imagen de ${p.nombre}`, loading: "lazy" }) : null,
    h("p", { class: "ayuda", text: [p.categoria?.nombre, p.activo ? "Activo" : "Desactivado", `Stock total: ${p.stock_total}`].filter(Boolean).join(" · ") }),
    p.descripcion ? h("p", { text: p.descripcion }) : null,
    tabla(columnas, p.variantes),
    editable ? accionesEdicion(p) : null,
    editable ? h("p", { class: "ayuda", text: "El stock no se edita acá: cambia solo con ventas, compras y movimientos (así el historial siempre cuadra)." }) : null,
  ].filter(Boolean));
  if (!dialogoDetalle.open) dialogoDetalle.showModal();
}

// ------------------------------------------------------------------ presentaciones (bultos)
async function verPresentaciones(p, v) {
  let lista;
  try {
    ({ data: lista } = await api("GET", `/api/v1/variantes/${v.id}/presentaciones`));
  } catch (error) {
    aviso(error.message, "error");
    return;
  }
  const editable = puede("productos.editar");
  const dialogo = abrirDetalle(`Presentaciones de ${v.sku}`,
    h("p", { class: "ayuda", text: "Un bulto agrupa una cantidad fija de unidades (por ejemplo, Caja x12). El stock se lleva siempre en unidades; al vender o comprar por bulto se convierte exacto." }),
    tabla([
      { titulo: "Presentación", celda: (x) => x.nombre },
      { titulo: "Unidades", celda: (x) => numero(x.factor), numero: true },
      { titulo: "Código de barras", celda: (x) => x.codigo_barras || "—" },
      { titulo: "Estado", celda: (x) => (x.activo ? "Activa" : "Desactivada") },
      ...(editable ? [{ titulo: "", celda: (x) => h("button", { type: "button", class: "boton boton-secundario boton-chico",
        text: x.activo ? "Desactivar" : "Activar", "aria-label": `${x.activo ? "Desactivar" : "Activar"} ${x.nombre}`,
        onclick: async () => {
          try {
            await conIntencion(`presentacion:${x.id}:${!x.activo}`, (clave) => api("PATCH", `/api/v1/presentaciones/${x.id}`, { cuerpo: { activo: !x.activo }, clave }));
            dialogo.close();
            verPresentaciones(p, v);
          } catch (error) { aviso(error.message, "error"); }
        } }) }] : []),
    ], lista, { vacio: "Esta variante se vende y compra solo por unidad." }),
    editable ? h("div", { class: "acciones" }, h("button", { type: "button", class: "boton boton-primario boton-chico", text: "+ Agregar presentación",
      onclick: () => { dialogo.close(); nuevaPresentacion(p, v); } })) : null);
}

function nuevaPresentacion(p, v) {
  abrirFormulario({
    titulo: `Nueva presentación de ${v.sku}`,
    campos: [
      { nombre: "nombre", etiqueta: "Nombre", requerido: true, ayuda: "Por ejemplo: Caja x12, Pack x6, Bolsa 25 u.", atributos: { maxlength: 60 } },
      { nombre: "factor", etiqueta: "Unidades por bulto", tipo: "number", requerido: true, ayuda: "Número entero, 2 o más.", atributos: { min: 2, max: 100000, step: 1 } },
      { nombre: "codigo_barras", etiqueta: "Código de barras del bulto (opcional)", atributos: { maxlength: 64 } },
    ],
    alGuardar: async (datos, claveIdem) => {
      await api("POST", `/api/v1/variantes/${v.id}/presentaciones`, { clave: claveIdem,
        cuerpo: { nombre: datos.nombre, factor: datos.factor, codigo_barras: datos.codigo_barras || null } });
      aviso("Presentación agregada.");
      verPresentaciones(p, v);
    },
  });
}

// ------------------------------------------------------------------ edición
const refrescar = (p) => { verDetalle(p.id); cargar(); };
const textoAtributos = (atributos) => Object.entries(atributos || {}).map(([k, v]) => `${k}=${v}`).join("; ");

function accionesEdicion(p) {
  const archivo = h("input", { type: "file", id: "imagen-archivo", accept: "image/jpeg,image/png,image/webp", class: "sr-solo",
    onchange: (e) => subirImagen(p, e.target) });
  return h("div", { class: "acciones" },
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Editar datos", onclick: () => editarProducto(p) }),
    p.tiene_variantes ? h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "+ Agregar variante", onclick: () => agregarVariante(p) }) : null,
    archivo,
    h("label", { for: "imagen-archivo", class: "boton boton-secundario boton-chico", text: p.imagen_url ? "Cambiar imagen" : "Subir imagen" }),
    p.imagen_url ? h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Quitar imagen", onclick: () => quitarImagen(p) }) : null);
}

async function editarProducto(p) {
  const opciones = [["", "Sin categoría"], ...(await categorias().catch(() => [])).map((c) => [String(c.id), c.nombre])];
  abrirFormulario({
    titulo: `Editar ${p.nombre}`,
    campos: [
      { nombre: "nombre", etiqueta: "Nombre", requerido: true, valor: p.nombre, atributos: { maxlength: 160 } },
      { nombre: "categoria_id", etiqueta: "Categoría", tipo: "select", opciones, valor: p.categoria?.id ?? "" },
      { nombre: "descripcion", etiqueta: "Descripción (opcional)", tipo: "textarea", valor: p.descripcion, atributos: { maxlength: 5000 } },
    ],
    alGuardar: async (datos, claveIdem) => {
      const cuerpo = { nombre: datos.nombre, descripcion: datos.descripcion || null, categoria_id: datos.categoria_id ? Number(datos.categoria_id) : null };
      await api("PATCH", `/api/v1/productos/${p.id}`, { cuerpo, clave: claveIdem });
      aviso("Producto actualizado.");
      refrescar(p);
    },
  });
}

function camposPrecio(v, conCosto) {
  return [
    ...(conCosto ? [{ nombre: "precio_compra", etiqueta: "Precio de compra", requerido: true, valor: v?.precio_compra?.replace(".", ","), atributos: { inputmode: "decimal" } }] : []),
    { nombre: "precio_venta", etiqueta: "Precio de venta", requerido: true, valor: v?.precio_venta?.replace(".", ","), atributos: { inputmode: "decimal" } },
    { nombre: "stock_minimo", etiqueta: "Stock mínimo (alerta de stock bajo)", tipo: "number", valor: v?.stock_minimo ?? 0, atributos: { min: 0, step: 1 } },
  ];
}

// Valida precios en el navegador (formato y máximo) antes de enviar.
function validarPrecios(datos, anterior) {
  const campos = {};
  for (const k of ["precio_compra", "precio_venta"]) {
    if (k in datos) {
      const mensaje = errorImporte(datos[k], { obligatorio: true });
      if (mensaje) campos[k] = [mensaje];
    }
  }
  if (Object.keys(campos).length) throw Object.assign(new ErrorApi(422, { message: "Revisá los precios.", details: { campos } }));
  if (aCentavos(datos.precio_venta) === 0n && datos.precio_venta !== anterior && !confirmarSinCargo([datos.sku])) {
    const mensaje = "Escribí el precio de venta.";
    throw new ErrorApi(422, { message: "No se guardó.", details: { campos: { precio_venta: [mensaje] } } });
  }
}

function editarVariante(p, v) {
  const conCosto = "precio_compra" in v;
  abrirFormulario({
    titulo: `Editar variante ${v.sku}`,
    campos: [
      { nombre: "sku", etiqueta: "SKU", requerido: true, valor: v.sku, atributos: { maxlength: 64 } },
      { nombre: "codigo_barras", etiqueta: "Código de barras (opcional)", valor: v.codigo_barras, atributos: { maxlength: 64 } },
      ...(p.tiene_variantes ? [{ nombre: "atributos", etiqueta: "Atributos", valor: textoAtributos(v.atributos), ayuda: "Por ejemplo: talle=M; color=Negro", atributos: { maxlength: 300 } }] : []),
      ...camposPrecio(v, conCosto),
      { nombre: "activo", etiqueta: "Variante activa (si no, deja de ofrecerse para vender)", tipo: "checkbox", valor: v.activo },
    ],
    alGuardar: async (datos, claveIdem) => {
      validarPrecios(datos, v.precio_venta.replace(".", ","));
      const nuevo = {
        sku: datos.sku,
        codigo_barras: datos.codigo_barras || null,
        ...("atributos" in datos ? { atributos: atributosDesdeTexto(datos.atributos) } : {}),
        ...(conCosto ? { precio_compra: importeTexto(datos.precio_compra) } : {}),
        precio_venta: importeTexto(datos.precio_venta),
        stock_minimo: datos.stock_minimo ?? 0,
        activo: datos.activo,
      };
      // Solo se envía lo que cambió: la auditoría registra exactamente eso.
      const actual = { ...v, atributos: v.atributos && Object.keys(v.atributos).length ? v.atributos : null };
      const cambios = Object.fromEntries(Object.entries(nuevo).filter(([k, val]) => JSON.stringify(val) !== JSON.stringify(actual[k])));
      if (!Object.keys(cambios).length) return;
      await api("PATCH", `/api/v1/variantes/${v.id}`, { cuerpo: cambios, clave: claveIdem });
      aviso(`Variante ${datos.sku} actualizada.`);
      refrescar(p);
    },
  });
}

function agregarVariante(p) {
  abrirFormulario({
    titulo: `Nueva variante de ${p.nombre}`,
    campos: [
      { nombre: "sku", etiqueta: "SKU", requerido: true, atributos: { maxlength: 64 } },
      { nombre: "atributos", etiqueta: "Atributos", requerido: true, ayuda: "Por ejemplo: talle=M; color=Negro", atributos: { maxlength: 300 } },
      { nombre: "codigo_barras", etiqueta: "Código de barras (opcional)", atributos: { maxlength: 64 } },
      ...camposPrecio(null, true),
      { nombre: "stock_inicial", etiqueta: "Stock inicial", tipo: "number", valor: 0, atributos: { min: 0, step: 1 } },
    ],
    alGuardar: async (datos, claveIdem) => {
      validarPrecios(datos);
      await api("POST", `/api/v1/productos/${p.id}/variantes`, { clave: claveIdem, cuerpo: {
        sku: datos.sku, atributos: atributosDesdeTexto(datos.atributos), codigo_barras: datos.codigo_barras || null,
        precio_compra: importeTexto(datos.precio_compra), precio_venta: importeTexto(datos.precio_venta),
        stock_minimo: datos.stock_minimo ?? 0, stock_inicial: datos.stock_inicial ?? 0,
      } });
      aviso("Variante agregada.");
      refrescar(p);
    },
  });
}

async function subirImagen(p, entrada) {
  const archivo = entrada.files[0];
  if (!archivo) return;
  const datos = new FormData();
  datos.append("imagen", archivo);
  try {
    await subir(`/api/v1/productos/${p.id}/imagen`, datos);
    aviso("Imagen actualizada.");
    refrescar(p);
  } catch (error) {
    aviso(error.message, "error");
  } finally {
    entrada.value = "";
  }
}

async function quitarImagen(p) {
  if (!confirm("¿Quitar la imagen del producto?")) return;
  try {
    await api("DELETE", `/api/v1/productos/${p.id}/imagen`);
    aviso("Imagen quitada.");
    refrescar(p);
  } catch (error) {
    aviso(error.message, "error");
  }
}

// ------------------------------------------------------------------ alta
// Los errores del servidor vienen por posición: al quitar una variante se renumeran las demás.
function numerarVariantes() {
  [...contenedorVariantes.children].forEach((fila, i) => {
    fila.querySelector("legend").textContent = `Variante ${i + 1}`;
    fila.querySelectorAll(".campo").forEach((campo) => {
      const entrada = campo.querySelector("input");
      entrada.id = `v${i}-${entrada.name}`;
      campo.querySelector("label").htmlFor = entrada.id;
      campo.querySelector(".campo-error").dataset.error = `variantes.${i}.${entrada.name}`;
    });
  });
}

function filaVariante() {
  const campo = (nombre, etiqueta, atributos = {}) => h("div", { class: "campo" }, h("label", { text: etiqueta }),
    h("input", { name: nombre, ...atributos }), h("p", { class: "campo-error", hidden: true }));
  const fila = h("fieldset", { class: "tarjeta variante" },
    h("legend", { class: "ayuda" }),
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
    contenedorVariantes.children.length ? h("button", { type: "button", class: "boton boton-peligro boton-chico", text: "Quitar variante", onclick: () => { fila.remove(); numerarVariantes(); } }) : null,
  );
  contenedorVariantes.append(fila);
  numerarVariantes();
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
  const sinCargo = precios.filter((i) => i.name === "precio_venta" && aCentavos(i.value) === 0n);
  if (sinCargo.length && !confirmarSinCargo(sinCargo.map((i) => i.closest("fieldset").querySelector("[name=sku]").value))) {
    sinCargo[0].focus();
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
cargarCategorias();
cargar();
