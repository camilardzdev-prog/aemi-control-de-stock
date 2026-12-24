// Importación en dos pasos: revisar (no guarda productos) y confirmar con el MISMO archivo
// (el servidor compara su huella SHA-256 con la de la revisión).
import { api, subir } from "../core/api.js";
import { olvidarCache } from "../core/cache.js";
import { cargador } from "../core/carga.js";
import { dinero, fechaHora, h, mostrarErrores, numero, paginacion, tabla } from "../core/formato.js";
import { aviso, ocupado } from "../core/ui.js";

const form = document.getElementById("form-importar");
const resultado = document.getElementById("resultado");
const errorGeneral = document.getElementById("error-importar");
const cargarLista = cargador(document.getElementById("lista"));
let pagina = 1;

const ESTADOS = { previsualizada: "Revisada, sin confirmar", confirmada: "Importada", descartada: "Descartada" };

function datosFormulario(extra = {}) {
  const datos = new FormData();
  datos.append("archivo", form.archivo.files[0]);
  if (form.crear_categorias.checked) datos.append("crear_categorias", "1");
  for (const [k, v] of Object.entries(extra)) datos.append(k, v);
  return datos;
}

function resumen(r) {
  return h("ul", { class: "lista" },
    h("li", {}, h("span", { text: "Filas leídas" }), h("strong", { text: numero(r.filas_total) })),
    h("li", {}, h("span", { text: "Filas válidas" }), h("strong", { text: numero(r.filas_validas) })),
    h("li", {}, h("span", { text: "Filas con error" }), h("strong", { text: numero(r.filas_con_error) })),
    r.filas_sin_cambios ? h("li", {}, h("span", { text: "Filas ya cargadas, sin cambios" }), h("strong", { text: numero(r.filas_sin_cambios) })) : null,
    h("li", {}, h("span", { text: "Productos a crear" }), h("strong", { text: numero(r.productos_a_crear) })),
    h("li", {}, h("span", { text: "Variantes a crear" }), h("strong", { text: numero(r.variantes_a_crear) })),
    r.categorias_a_crear?.length ? h("li", {}, h("span", { text: "Categorías nuevas" }), h("strong", { text: r.categorias_a_crear.join(", ") })) : null);
}

/** Los importes como los entendió el servidor, para ver un separador mal leído antes de confirmar. */
function muestra(r) {
  const filas = r.muestra.flatMap((p) => p.variantes.map((v) => ({ ...v, nombre: p.nombre })));
  return [
    h("h4", { text: r.productos_a_crear > r.muestra.length ? `Primeros ${r.muestra.length} productos a crear` : "Productos a crear" }),
    tabla([
      { titulo: "Producto", celda: (v) => [v.nombre, ...Object.values(v.atributos || {})].join(" · ") },
      { titulo: "SKU", celda: (v) => v.sku },
      { titulo: "Costo", celda: (v) => dinero(v.precio_compra), numero: true },
      { titulo: "Precio de venta", celda: (v) => dinero(v.precio_venta), numero: true },
      { titulo: "Stock inicial", celda: (v) => numero(v.stock_inicial), numero: true },
    ], filas),
  ];
}

const enCero = ({ precios_en_cero: n }) => (n === 1
  ? "1 variante queda con precio de venta $ 0 y se entregará sin cargo"
  : `${numero(n)} variantes quedan con precio de venta $ 0 y se entregarán sin cargo`);

function mostrarRevision(r) {
  const id = r.importacion.id;
  const hayErrores = r.filas_con_error > 0;
  const botones = h("div", { class: "acciones" },
    h("button", { type: "button", class: "boton boton-secundario", text: "Descartar", onclick: () => descartar(id) }),
    r.filas_validas > 0
      ? h("button", { type: "button", class: "boton boton-primario", text: hayErrores ? `Importar solo las filas válidas (${r.filas_validas})` : "Confirmar importación",
          onclick: (e) => confirmar(r, e.currentTarget) })
      : null);
  // replaceChildren convertiría un null en el texto "null": se filtran las partes vacías.
  resultado.replaceChildren(...[
    h("h3", { text: "Resultado de la revisión" }),
    r.archivo_ya_importado ? h("p", { class: "alerta alerta-error", role: "alert", text: "Este mismo archivo ya se importó antes. Revisá que no vayas a duplicar productos." }) : null,
    resumen(r),
    r.filas_sin_cambios ? h("p", { class: "alerta", text: hayErrores || r.filas_validas
      ? "Las filas ya cargadas no se tocan, y tampoco su stock."
      : "Todo lo que hay en el archivo ya está cargado igual: no hay nada para importar. El stock no se modifica." }) : null,
    r.precios_en_cero ? h("p", { class: "alerta alerta-aviso", text: `Atención: ${enCero(r)}.` }) : null,
    ...(r.filas_validas ? muestra(r) : []),
    hayErrores ? h("h4", { text: "Errores por fila (corregilos en el archivo y volvé a subirlo, o importá solo las filas válidas)" }) : null,
    hayErrores ? tabla([
      { titulo: "Fila", celda: (e) => e.fila, numero: true },
      { titulo: "Columna", celda: (e) => e.columna || "—" },
      { titulo: "Problema", celda: (e) => e.mensaje },
    ], r.errores) : null,
    r.errores_omitidos ? h("p", { class: "ayuda", text: `Y ${r.errores_omitidos} error(es) más.` }) : null,
    botones,
  ].filter(Boolean));
  resultado.querySelector("button")?.focus();
}

// La revisión vale solo para el archivo y las opciones con que se hizo.
form.addEventListener("change", () => resultado.replaceChildren());

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  errorGeneral.hidden = true;
  resultado.replaceChildren();
  if (!form.archivo.files.length) {
    mostrarErrores(form, { campos: { archivo: ["Elegí un archivo .xlsx o .csv."] } });
    return;
  }
  const boton = form.querySelector("[type=submit]");
  ocupado(boton, true, "Revisando…");
  try {
    const { data } = await subir("/api/v1/importaciones", datosFormulario());
    mostrarErrores(form, null);
    mostrarRevision(data);
    cargar();
  } catch (error) {
    mostrarErrores(form, error);
    errorGeneral.textContent = error.message;
    errorGeneral.hidden = false;
  } finally {
    ocupado(boton, false);
  }
});

async function confirmar(r, boton) {
  const id = r.importacion.id;
  const omitir = r.filas_con_error > 0;
  const aviso0 = r.precios_en_cero ? `${enCero(r)}. ` : "";
  if (!confirm(`${aviso0}¿Crear estos productos? La importación no se puede deshacer automáticamente (los productos se pueden desactivar).`)) return;
  ocupado(boton, true, "Importando…");
  try {
    const { data } = await subir(`/api/v1/importaciones/${id}/confirmar`, datosFormulario(omitir ? { omitir_filas_con_error: "1" } : {}));
    resultado.replaceChildren(h("p", { class: "alerta", role: "status", text: `Listo: se crearon ${data.productos_creados ?? data.importacion.filas_validas} producto(s).` }));
    form.reset();
    olvidarCache("categorias");
    aviso("Importación confirmada.");
    cargar();
  } catch (error) {
    aviso(error.message, "error");
    ocupado(boton, false);
  }
}

async function descartar(id) {
  try {
    await api("POST", `/api/v1/importaciones/${id}/descartar`, { cuerpo: {} });
    resultado.replaceChildren();
    form.reset();
    aviso("Revisión descartada: no se creó nada.");
    cargar();
  } catch (error) {
    aviso(error.message, "error");
  }
}

function cargar() {
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/importaciones?pagina=${pagina}&por_pagina=10`, { signal });
    return [tabla([
      { titulo: "Fecha", celda: (i) => fechaHora(i.creado_en) },
      { titulo: "Archivo", celda: (i) => i.archivo },
      { titulo: "Estado", celda: (i) => ESTADOS[i.estado] || i.estado },
      { titulo: "Filas", celda: (i) => numero(i.filas_total), numero: true },
      { titulo: "Válidas", celda: (i) => numero(i.filas_validas), numero: true },
      { titulo: "Con error", celda: (i) => numero(i.filas_con_error), numero: true },
    ], r.data, { vacio: "Todavía no hubo importaciones." }), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

cargar();
