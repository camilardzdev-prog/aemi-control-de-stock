// Listas de precios y escalas por cantidad (permiso precios.editar).
import { api, nuevaClave } from "../core/api.js";
import { cargador } from "../core/carga.js";
import { aCentavos, aTexto, errorCantidad, errorImporte } from "../core/decimal.js";
import { abrirFormulario } from "../core/dialogo.js";
import { dinero, h, mostrarErrores, numero, tabla } from "../core/formato.js";
import { selectorVariantes } from "../core/selector.js";
import { aviso, confirmarSinCargo, ocupado } from "../core/ui.js";

const cargarListas = cargador(document.getElementById("listas"));
const cargarEscalas = cargador(document.getElementById("escalas"));
const formEscala = document.getElementById("form-escala");
let listaActual = null;
let varianteActual = null;

function cargar() {
  return cargarListas(async (signal) => {
    const { data } = await api("GET", "/api/v1/listas-precios?activo=todos&por_pagina=100", { signal });
    return tabla([
      { titulo: "Lista", celda: (l) => h("button", { type: "button", class: "boton-enlace", text: l.nombre, onclick: () => elegir(l) }) },
      { titulo: "Descripción", celda: (l) => l.descripcion || "—" },
      { titulo: "Escalas", celda: (l) => numero(l.escalas), numero: true },
      { titulo: "Estado", celda: (l) => (l.activo ? "Activa" : "Desactivada") },
      { titulo: "", celda: (l) => h("div", { class: "acciones" },
        h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Editar", "aria-label": `Editar ${l.nombre}`, onclick: () => formulario(l) }),
        h("button", { type: "button", class: "boton boton-secundario boton-chico", text: l.activo ? "Desactivar" : "Activar",
          "aria-label": `${l.activo ? "Desactivar" : "Activar"} ${l.nombre}`, onclick: () => cambiarActivo(l) })) },
    ], data, { vacio: "Todavía no hay listas: todos los clientes pagan el precio base." });
  });
}

function formulario(lista = null) {
  abrirFormulario({
    titulo: lista ? `Editar ${lista.nombre}` : "Nueva lista de precios",
    campos: [
      { nombre: "nombre", etiqueta: "Nombre", requerido: true, valor: lista?.nombre, ayuda: "Por ejemplo: Mayorista, Distribuidores.", atributos: { maxlength: 80 } },
      { nombre: "descripcion", etiqueta: "Descripción (opcional)", valor: lista?.descripcion, atributos: { maxlength: 255 } },
    ],
    alGuardar: async (datos, clave) => {
      const cuerpo = { nombre: datos.nombre, descripcion: datos.descripcion || null };
      if (lista) await api("PATCH", `/api/v1/listas-precios/${lista.id}`, { cuerpo, clave });
      else await api("POST", "/api/v1/listas-precios", { cuerpo, clave });
      aviso(lista ? "Lista actualizada." : "Lista creada.");
      cargar();
    },
  });
}

async function cambiarActivo(l) {
  try {
    await api("PATCH", `/api/v1/listas-precios/${l.id}`, { cuerpo: { activo: !l.activo }, clave: nuevaClave() });
    aviso(l.activo ? "Lista desactivada: sus clientes pasan a pagar el precio base." : "Lista activada.");
    cargar();
  } catch (error) {
    aviso(error.message, "error");
  }
}

function elegir(lista) {
  listaActual = lista;
  document.getElementById("bloque-escalas").hidden = false;
  document.getElementById("t-escalas").textContent = `Escalas de "${lista.nombre}"`;
  cargarDeLista();
  document.getElementById("bloque-escalas").scrollIntoView({ block: "start" });
}

function cargarDeLista() {
  return cargarEscalas(async (signal) => {
    const { data } = await api("GET", `/api/v1/listas-precios/${listaActual.id}/escalas`, { signal });
    return tabla([
      { titulo: "Producto", celda: (e) => h("span", {}, e.producto, h("br"), h("span", { class: "ayuda", text: e.sku })) },
      { titulo: "Desde", celda: (e) => `${numero(e.cantidad_minima)} u.`, numero: true },
      { titulo: "Precio por unidad", celda: (e) => dinero(e.precio), numero: true },
      { titulo: "Precio base", celda: (e) => dinero(e.precio_base), numero: true },
      { titulo: "", celda: (e) => h("button", { type: "button", class: "boton boton-peligro boton-chico", text: "Quitar",
        "aria-label": `Quitar escala de ${e.sku} desde ${e.cantidad_minima}`, onclick: () => quitar(e) }) },
    ], data.escalas, { vacio: "Esta lista todavía no tiene precios: buscá un producto para agregar la primera escala." });
  });
}

async function quitar(escala) {
  if (!confirm(`¿Quitar el precio de ${escala.sku} desde ${escala.cantidad_minima} u.?`)) return;
  try {
    await api("DELETE", `/api/v1/listas-precios/${listaActual.id}/escalas/${escala.id}`);
    aviso("Escala quitada.");
    cargarDeLista();
    cargar();
  } catch (error) {
    aviso(error.message, "error");
  }
}

selectorVariantes(document.getElementById("buscador"), (variante, producto) => {
  varianteActual = variante;
  formEscala.hidden = false;
  document.getElementById("escala-variante").textContent = `${producto.nombre} · ${variante.sku} · precio base ${dinero(variante.precio_venta)}`;
  formEscala.precio.focus();
}, { etiqueta: "Producto al que le ponés precio" });

formEscala.addEventListener("submit", async (e) => {
  e.preventDefault();
  const campos = {};
  const precioMal = errorImporte(formEscala.precio.value, { obligatorio: true });
  const minimaMal = errorCantidad(formEscala.cantidad_minima.value);
  if (precioMal) campos.precio = [precioMal];
  if (minimaMal) campos.cantidad_minima = [minimaMal];
  mostrarErrores(formEscala, { campos });
  if (precioMal || minimaMal) return;
  if (aCentavos(formEscala.precio.value) === 0n && !confirmarSinCargo([varianteActual.sku])) return;
  const boton = formEscala.querySelector("[type=submit]");
  ocupado(boton, true, "Guardando…");
  try {
    await api("PUT", `/api/v1/listas-precios/${listaActual.id}/escalas`, { clave: nuevaClave(), cuerpo: {
      variante_id: varianteActual.id,
      cantidad_minima: Number(formEscala.cantidad_minima.value),
      precio: aTexto(aCentavos(formEscala.precio.value)),
    } });
    mostrarErrores(formEscala, null);
    aviso("Escala guardada.");
    formEscala.precio.value = "";
    cargarDeLista();
    cargar();
  } catch (error) {
    mostrarErrores(formEscala, error);
    aviso(error.message, "error");
  } finally {
    ocupado(boton, false);
  }
});

document.getElementById("nueva").addEventListener("click", () => formulario());
cargar();
