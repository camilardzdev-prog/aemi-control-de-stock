// Categorías: listado, alta, edición y activación. Al cambiar algo se renueva la caché
// de categorías que usan Productos e Informes.
import { api, nuevaClave } from "../core/api.js";
import { olvidarCache } from "../core/cache.js";
import { cargador } from "../core/carga.js";
import { abrirFormulario } from "../core/dialogo.js";
import { consulta, h, numero, paginacion, reemplazarFila, tabla } from "../core/formato.js";
import { aviso, esperar } from "../core/ui.js";

const filtros = document.getElementById("filtros");
const lista = document.getElementById("lista");
const cargarLista = cargador(lista, { filtros });
const clave = (c) => c.id;
let pagina = 1;

const columnas = [
  { titulo: "Categoría", celda: (c) => c.nombre },
  { titulo: "Descripción", celda: (c) => c.descripcion || "—" },
  { titulo: "Productos activos", celda: (c) => numero(c.productos_activos ?? 0), numero: true },
  { titulo: "Estado", celda: (c) => (c.activo ? "Activa" : "Desactivada") },
  { titulo: "Acciones", celda: (c) => h("div", { class: "acciones" },
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Editar", "aria-label": `Editar ${c.nombre}`, onclick: () => formulario(c) }),
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: c.activo ? "Desactivar" : "Activar", "aria-label": `${c.activo ? "Desactivar" : "Activar"} ${c.nombre}`, onclick: () => cambiarActivo(c) })) },
];

function cargar() {
  const datos = Object.fromEntries(new FormData(filtros));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/categorias?${consulta({ ...datos, pagina, por_pagina: 25 })}`, { signal });
    return [tabla(columnas, r.data, { vacio: "No hay categorías con esos filtros.", clave }), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

function formulario(categoria = null) {
  abrirFormulario({
    titulo: categoria ? `Editar ${categoria.nombre}` : "Nueva categoría",
    campos: [
      { nombre: "nombre", etiqueta: "Nombre", requerido: true, valor: categoria?.nombre, atributos: { maxlength: 80 } },
      { nombre: "descripcion", etiqueta: "Descripción (opcional)", valor: categoria?.descripcion, atributos: { maxlength: 255 } },
    ],
    alGuardar: async (datos, claveIdem) => {
      const cuerpo = { nombre: datos.nombre, descripcion: datos.descripcion || null };
      if (categoria) {
        const { data } = await api("PATCH", `/api/v1/categorias/${categoria.id}`, { cuerpo, clave: claveIdem });
        reemplazarFila(lista, columnas, { productos_activos: categoria.productos_activos, ...data }, clave) || cargar();
      } else {
        await api("POST", "/api/v1/categorias", { cuerpo, clave: claveIdem });
        cargar();
      }
      olvidarCache("categorias");
      aviso(categoria ? "Categoría actualizada." : "Categoría creada.");
    },
  });
}

async function cambiarActivo(c) {
  try {
    await api("PATCH", `/api/v1/categorias/${c.id}`, { cuerpo: { activo: !c.activo }, clave: nuevaClave() });
    olvidarCache("categorias");
    aviso(`Categoría ${c.activo ? "desactivada" : "activada"}.`);
    cargar();
  } catch (error) {
    aviso(error.message, "error");
  }
}

const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
filtros.addEventListener("input", filtrar);
filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
document.getElementById("nuevo").addEventListener("click", () => formulario());
cargar();
