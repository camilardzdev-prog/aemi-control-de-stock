// Proveedores: listado, alta, edición, activación y detalle (productos asociados y compras).
import { api, nuevaClave } from "../core/api.js";
import { cargador } from "../core/carga.js";
import { abrirDetalle, abrirFormulario, datosDefinicion } from "../core/dialogo.js";
import { consulta, dinero, fechaHora, h, paginacion, puede, reemplazarFila, tabla } from "../core/formato.js";
import { aviso, esperar } from "../core/ui.js";

const filtros = document.getElementById("filtros");
const lista = document.getElementById("lista");
const cargarLista = cargador(lista, { filtros });
const editar = puede("proveedores.editar");
let pagina = 1;

const CAMPOS = [
  { nombre: "nombre_comercial", etiqueta: "Nombre comercial", requerido: true, atributos: { maxlength: 160 } },
  { nombre: "razon_social", etiqueta: "Razón social (opcional)", atributos: { maxlength: 160 } },
  { nombre: "cuit", etiqueta: "CUIT (opcional)", ayuda: "11 dígitos, con o sin guiones.", atributos: { maxlength: 20, inputmode: "numeric" } },
  { nombre: "telefono", etiqueta: "Teléfono (opcional)", atributos: { maxlength: 40, type: "tel" } },
  { nombre: "email", etiqueta: "Email (opcional)", tipo: "email", ayuda: "Se usa para los pedidos de reposición.", atributos: { maxlength: 190 } },
  { nombre: "direccion", etiqueta: "Dirección (opcional)", atributos: { maxlength: 255 } },
  { nombre: "notas", etiqueta: "Notas (opcional)", tipo: "textarea", atributos: { maxlength: 2000 } },
];
const nulos = (datos) => Object.fromEntries(Object.entries(datos).map(([k, v]) => [k, v === "" ? null : v]));
const clave = (p) => p.id;

const columnas = [
  { titulo: "Proveedor", celda: (p) => h("button", { type: "button", class: "boton-enlace", text: p.nombre_comercial, onclick: () => verDetalle(p.id) }) },
  { titulo: "CUIT", celda: (p) => p.cuit || "—" },
  { titulo: "Teléfono", celda: (p) => p.telefono || "—" },
  { titulo: "Email", celda: (p) => p.email || "—" },
  { titulo: "Estado", celda: (p) => (p.activo ? "Activo" : "Desactivado") },
  ...(editar ? [{ titulo: "Acciones", celda: (p) => h("div", { class: "acciones" },
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Editar", "aria-label": `Editar ${p.nombre_comercial}`, onclick: () => formulario(p) }),
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: p.activo ? "Desactivar" : "Activar", onclick: () => cambiarActivo(p) })) }] : []),
];

function cargar() {
  const datos = Object.fromEntries(new FormData(filtros));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/proveedores?${consulta({ ...datos, pagina, por_pagina: 20 })}`, { signal });
    return [tabla(columnas, r.data, { vacio: "No hay proveedores con esos filtros.", clave }), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

function formulario(proveedor = null) {
  abrirFormulario({
    titulo: proveedor ? `Editar ${proveedor.nombre_comercial}` : "Nuevo proveedor",
    campos: CAMPOS.map((c) => ({ ...c, valor: proveedor?.[c.nombre] ?? "" })),
    alGuardar: async (datos, claveIdem) => {
      if (proveedor) {
        const { data } = await api("PATCH", `/api/v1/proveedores/${proveedor.id}`, { cuerpo: nulos(datos), clave: claveIdem });
        reemplazarFila(lista, columnas, data, clave) || cargar();
        aviso("Proveedor actualizado.");
      } else {
        await api("POST", "/api/v1/proveedores", { cuerpo: nulos(datos), clave: claveIdem });
        aviso("Proveedor creado.");
        cargar();
      }
    },
  });
}

async function cambiarActivo(p) {
  if (!confirm(`¿${p.activo ? "Desactivar" : "Activar"} a ${p.nombre_comercial}? No se borra: conserva sus compras.`)) return;
  try {
    const { data } = await api("PATCH", `/api/v1/proveedores/${p.id}`, { cuerpo: { activo: !p.activo }, clave: nuevaClave() });
    aviso(`Proveedor ${data.activo ? "activado" : "desactivado"}.`);
    cargar();
  } catch (error) {
    aviso(error.message, "error");
  }
}

async function verDetalle(id) {
  try {
    const { data: p } = await api("GET", `/api/v1/proveedores/${id}`);
    abrirDetalle(p.nombre_comercial,
      datosDefinicion([
        ["Razón social", p.razon_social], ["CUIT", p.cuit], ["Teléfono", p.telefono], ["Email", p.email],
        ["Dirección", p.direccion], ["Notas", p.notas], ["Estado", p.activo ? "Activo" : "Desactivado"],
        ...(p.compras ? [["Compras confirmadas", String(p.compras.cantidad ?? "—")], ["Total comprado", dinero(p.compras.total)], ["Última compra", fechaHora(p.compras.ultima)]] : []),
      ]),
      h("h3", { text: "Productos que provee" }),
      tabla([{ titulo: "Producto", celda: (x) => x.nombre || x.producto || "—" }, { titulo: "Código del proveedor", celda: (x) => x.codigo_proveedor || "—" }],
        p.productos || [], { vacio: "Todavía no tiene productos asociados (se asocian al registrar una compra)." }));
  } catch (error) {
    aviso(error.message, "error");
  }
}

const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
filtros.addEventListener("input", filtrar);
filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
if (editar) {
  const boton = document.getElementById("nuevo");
  boton.hidden = false;
  boton.addEventListener("click", () => formulario());
}
cargar();
