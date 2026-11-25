// Piezas de interfaz de la operativa mayorista, compartidas por Ventas, Pedidos y Compras:
// - controlCantidad: cantidad en unidades o en presentaciones (bultos), con la equivalencia
//   exacta en unidades base (enteros: cantidad x factor, sin decimales ni redondeos).
// - selectorCliente: búsqueda de clientes (espera al tipear y cancela búsquedas viejas).
// - itemDe: arma el ítem que se envía (el servidor recalcula y valida todo).
import { api, esCancelado } from "./api.js";
import { h } from "./formato.js";
import { esperar } from "./ui.js";

const presentacionesPorVariante = new Map();

/** Presentaciones activas de una variante (una sola petición por variante y página). */
export function presentaciones(varianteId) {
  if (!presentacionesPorVariante.has(varianteId)) {
    presentacionesPorVariante.set(varianteId, api("GET", `/api/v1/variantes/${varianteId}/presentaciones?activas=1`)
      .then((r) => r.data)
      .catch((error) => { presentacionesPorVariante.delete(varianteId); throw error; }));
  }
  return presentacionesPorVariante.get(varianteId);
}

/** Ítem para la API: unidades base, o presentación + cantidad de bultos. */
export function itemDe(fila) {
  return fila.presentacion
    ? { variante_id: fila.variante.id, presentacion_id: fila.presentacion.id, cantidad_presentacion: fila.cantidadPresentacion }
    : { variante_id: fila.variante.id, cantidad: fila.cantidad };
}

/**
 * Control de cantidad para una fila {variante, presentacion, cantidadPresentacion, cantidad}.
 * Si la variante no tiene presentaciones, se ve solo el número (unidades).
 */
export function controlCantidad(fila, nombre, alCambiar) {
  const entrada = h("input", { type: "number", min: 1, step: 1, inputmode: "numeric", class: "cantidad",
    value: fila.presentacion ? fila.cantidadPresentacion : fila.cantidad, "aria-label": `Cantidad de ${nombre}` });
  const unidad = h("select", { class: "unidad", "aria-label": `Unidad de ${nombre}`, hidden: true }, h("option", { value: "", text: "Unidades" }));
  const equivalencia = h("span", { class: "ayuda equivalencia", "aria-live": "polite" });
  let lista = [];

  const aplicar = () => {
    const n = Math.max(1, Math.trunc(Number(entrada.value)) || 1);
    const elegida = lista.find((p) => String(p.id) === unidad.value) || null;
    fila.presentacion = elegida;
    if (elegida) {
      fila.cantidadPresentacion = n;
      fila.cantidad = n * elegida.factor; // enteros: exacto
      equivalencia.textContent = `= ${fila.cantidad} u.`;
    } else {
      fila.cantidadPresentacion = null;
      fila.cantidad = n;
      equivalencia.textContent = "";
    }
    alCambiar();
  };

  presentaciones(fila.variante.id).then((datos) => {
    lista = datos;
    for (const p of datos) unidad.append(h("option", { value: p.id, text: `${p.nombre} (x${p.factor})`, selected: fila.presentacion?.id === p.id || null }));
    unidad.hidden = datos.length === 0;
    if (fila.presentacion) equivalencia.textContent = `= ${fila.cantidad} u.`;
  }).catch(() => { unidad.hidden = true; });

  entrada.addEventListener("input", aplicar);
  unidad.addEventListener("change", aplicar);
  return h("div", { class: "cantidad-presentacion" }, entrada, unidad, equivalencia);
}

/**
 * Buscador de clientes. alCambiar(cliente|null) se llama al elegir o quitar.
 * @returns {{cliente: () => object|null, elegir: (c: object|null) => void}}
 */
export function selectorCliente(contenedor, { alCambiar = () => {}, etiqueta = "Cliente (opcional)", ayuda = "" } = {}) {
  const id = `cli-${Math.random().toString(36).slice(2, 8)}`;
  const entrada = h("input", { id, type: "search", autocomplete: "off", placeholder: "Nombre, razón social o CUIT", "aria-describedby": `${id}-ayuda` });
  const resultados = h("div", { class: "lista-resultados", "aria-live": "polite" });
  const elegido = h("div", { class: "cliente-elegido", hidden: true });
  let actual = null;
  let enCurso = null;

  function elegir(cliente) {
    actual = cliente;
    resultados.replaceChildren();
    entrada.value = "";
    entrada.hidden = Boolean(cliente);
    elegido.hidden = !cliente;
    elegido.replaceChildren(...(cliente ? [
      h("strong", { text: cliente.nombre }),
      h("span", { class: "ayuda", text: [cliente.lista_precio ? `Lista: ${cliente.lista_precio.nombre}` : "Precio de lista base",
        cliente.condicion === "cuenta_corriente" ? "Cuenta corriente" : "Contado"].join(" · ") }),
      h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Quitar", "aria-label": `Quitar el cliente ${cliente.nombre}`,
        onclick: () => { elegir(null); entrada.focus(); } }),
    ] : []));
    alCambiar(cliente);
  }

  async function buscar() {
    const texto = entrada.value.trim();
    enCurso?.abort();
    if (texto.length < 2) { resultados.replaceChildren(); return; }
    const controlador = new AbortController();
    enCurso = controlador;
    try {
      const { data } = await api("GET", `/api/v1/clientes?${new URLSearchParams({ q: texto, por_pagina: 8 })}`, { signal: controlador.signal });
      if (enCurso !== controlador) return;
      resultados.replaceChildren(...(data.length ? data.map((c) => h("button", { type: "button", class: "resultado-cliente",
        onclick: () => elegir(c) }, h("strong", { text: c.nombre }), h("span", { class: "ayuda", text: [c.razon_social, c.cuit].filter(Boolean).join(" · ") || " " })))
        : [h("p", { class: "ayuda", text: "Sin coincidencias." })]));
    } catch (error) {
      if (!esCancelado(error)) resultados.replaceChildren(h("p", { class: "campo-error", role: "alert", text: error.message }));
    }
  }

  const buscarAlTipear = esperar(buscar, 300);
  entrada.addEventListener("input", buscarAlTipear);
  entrada.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); buscarAlTipear.ahora(); } });
  contenedor.append(h("div", { class: "campo" }, h("label", { for: id, text: etiqueta }), entrada, elegido,
    h("p", { class: "ayuda", id: `${id}-ayuda`, text: ayuda || "Escribí al menos 2 letras del nombre o el CUIT." })), resultados);
  return { cliente: () => actual, elegir };
}

/**
 * Suma un producto al carrito (Map variante_id -> fila). Si el buscador encontró el código
 * de un bulto (variante.presentacion_escaneada), se carga ese bulto; si la fila ya existe,
 * se suma un bulto o una unidad según cómo se esté cargando. Devuelve la fila.
 */
export function agregarAlCarrito(carrito, variante, producto, extra = {}) {
  const bulto = variante.presentacion_escaneada || null;
  const fila = carrito.get(variante.id);
  if (!fila) {
    const nueva = bulto
      ? { variante, producto, presentacion: bulto, cantidadPresentacion: 1, cantidad: bulto.factor, ...extra }
      : { variante, producto, presentacion: null, cantidadPresentacion: null, cantidad: 1, ...extra };
    carrito.set(variante.id, nueva);
    return nueva;
  }
  if (fila.presentacion && (!bulto || bulto.id === fila.presentacion.id)) {
    fila.cantidadPresentacion += 1;
    fila.cantidad = fila.cantidadPresentacion * fila.presentacion.factor;
  } else {
    // Unidades sueltas, o un bulto distinto del de la fila: se suma en unidades (exacto).
    fila.cantidad += bulto ? bulto.factor : 1;
    fila.presentacion = null;
    fila.cantidadPresentacion = null;
  }
  return fila;
}
