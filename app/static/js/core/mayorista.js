// Piezas de interfaz de la operativa mayorista, compartidas por Ventas, Pedidos y Compras:
// - controlCantidad: cantidad en unidades o en presentaciones (bultos), con la equivalencia
//   exacta en unidades base (enteros: cantidad x factor, sin decimales ni redondeos).
// - selectorCliente: búsqueda de clientes (espera al tipear y cancela búsquedas viejas).
// - celdaProducto: foto, nombre y código de una fila.
// - itemDe: arma el ítem que se envía (el servidor recalcula y valida todo).
import { api, esCancelado } from "./api.js";
import { leerCampos, ponerCampos } from "./borrador.js";
import { errorCantidad } from "./decimal.js";
import { atributosTexto, h } from "./formato.js";
import { icono } from "./iconos.js";
import { aviso, esperar } from "./ui.js";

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

/** Foto (la trae el buscador, sin otra consulta), nombre, SKU y atributos de una fila cargada. */
export function celdaProducto({ producto, variante }) {
  const foto = h("span", { class: "miniatura" }, icono("producto"));
  if (producto.imagen_url) {
    const imagen = h("img", { src: producto.imagen_url, alt: "", width: 44, height: 44, loading: "lazy", decoding: "async",
      onerror: () => imagen.replaceWith(icono("producto")) });
    foto.replaceChildren(imagen);
  }
  return h("div", { class: "producto-fila" }, foto,
    h("span", {}, producto.nombre, h("br"), h("span", { class: "ayuda", text: [variante.sku, atributosTexto(variante.atributos)].filter(Boolean).join(" · ") })));
}

/** Importe de la línea. Se calla para el lector de pantalla, que ya anuncia el total. */
export const celdaSubtotal = (texto) => h("span", { class: "subtotal-linea", "aria-live": "off", text: texto });

/** Ítem para la API: unidades base, o presentación + cantidad de bultos. */
export function itemDe(fila) {
  return fila.presentacion
    ? { variante_id: fila.variante.id, presentacion_id: fila.presentacion.id, cantidad_presentacion: fila.cantidadPresentacion }
    : { variante_id: fila.variante.id, cantidad: fila.cantidad };
}

/** Primera fila con una cantidad que no se puede registrar (o undefined). */
export const conCantidadInvalida = (items) => [...items.values()].find((f) => f.errorCantidad);

/**
 * Campo de cantidad de una fila. Si lo escrito no sirve, lo deja a la vista con el motivo y
 * marca la fila (errorCantidad, escrito) hasta que se corrija. alEscribir(n) recibe solo
 * cantidades válidas; alCambiar se llama siempre.
 */
export function campoCantidad(fila, nombre, { valor, alEscribir, alCambiar, clase = "cantidad", minimo = 1 }) {
  const id = `cantidad-${fila.variante.id}`;
  const error = h("p", { class: "campo-error", id: `${id}-error`, hidden: true });
  // De texto: un campo numérico oculta lo que no entiende ("2,5" o "-") y no se podría explicar.
  const entrada = h("input", { id, type: "text", inputmode: "numeric", autocomplete: "off", class: clase, value: fila.escrito ?? valor,
    "aria-label": `Cantidad de ${nombre}`, "aria-describedby": `${id}-error` });
  const revisar = () => {
    fila.errorCantidad = errorCantidad(entrada.value, { minimo });
    fila.escrito = fila.errorCantidad ? entrada.value : null;
    error.textContent = fila.errorCantidad || "";
    error.hidden = !fila.errorCantidad;
    entrada.toggleAttribute("aria-invalid", Boolean(fila.errorCantidad));
    if (!fila.errorCantidad) alEscribir(Number(entrada.value));
  };
  if (fila.escrito != null) revisar();
  entrada.addEventListener("input", () => { revisar(); alCambiar(); });
  return { entrada, error, revisar };
}

/**
 * Control de cantidad para una fila {variante, presentacion, cantidadPresentacion, cantidad}.
 * Si la variante no tiene presentaciones, se ve solo el número (unidades).
 *
 * El bulto que ya trae la fila (escaneado) está disponible desde el primer momento: editar
 * la cantidad mientras la lista de bultos carga, o si no pudo cargarse, nunca convierte
 * bultos en unidades. La unidad solo cambia si alguien la elige.
 */
export function controlCantidad(fila, nombre, alCambiar) {
  const unidad = h("select", { class: "unidad", "aria-label": `Unidad de ${nombre}`, hidden: !fila.presentacion }, h("option", { value: "", text: "Unidades" }));
  const equivalencia = h("span", { class: "ayuda equivalencia", "aria-live": "polite" });
  const fallo = h("span", { class: "ayuda", role: "status", hidden: true });
  const opciones = new Map(); // valor del <option> -> presentación
  const ofrecer = (p) => {
    if (opciones.has(String(p.id))) return;
    opciones.set(String(p.id), p);
    unidad.append(h("option", { value: p.id, text: `${p.nombre} (x${p.factor})` }));
  };

  const aplicar = (n) => {
    const elegida = opciones.get(unidad.value) || null;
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
  };

  async function cargarBultos() {
    fallo.hidden = true;
    try {
      (await presentaciones(fila.variante.id)).forEach(ofrecer);
      unidad.hidden = opciones.size === 0;
    } catch {
      fallo.replaceChildren("No se pudieron cargar los bultos. ",
        h("button", { type: "button", class: "boton-enlace", text: "Reintentar", "aria-label": `Reintentar la carga de bultos de ${nombre}`, onclick: cargarBultos }));
      fallo.hidden = false;
    }
  }

  if (fila.presentacion) {
    ofrecer(fila.presentacion);
    unidad.value = String(fila.presentacion.id);
    equivalencia.textContent = `= ${fila.cantidad} u.`;
  }
  cargarBultos();

  const { entrada, error, revisar } = campoCantidad(fila, nombre, {
    valor: fila.presentacion ? fila.cantidadPresentacion : fila.cantidad, alEscribir: aplicar, alCambiar: () => cambio() });
  function cambio() {
    if (fila.errorCantidad) equivalencia.textContent = "";
    alCambiar();
  }
  unidad.addEventListener("change", () => { fila.presentacion = opciones.get(unidad.value) || null; revisar(); cambio(); });
  return h("div", { class: "cantidad-presentacion" }, entrada, unidad, equivalencia, fallo, error);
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
 * se suma un bulto o una unidad según cómo se esté cargando. Devuelve la fila. A una cantidad
 * por corregir no se le suma nada: no se sabe cuánto había.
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
  if (fila.errorCantidad) {
    aviso(`Corregí la cantidad de ${producto.nombre} antes de agregar más.`, "error");
    return fila;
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

const VARIANTES_POR_CONSULTA = 50;

/** Variantes vigentes por id, con su producto: Map id -> variante. Las desactivadas no vienen. */
async function variantesPorId(ids) {
  const encontradas = new Map();
  for (let i = 0; i < ids.length; i += VARIANTES_POR_CONSULTA) {
    const { data } = await api("GET", `/api/v1/variantes?ids=${ids.slice(i, i + VARIANTES_POR_CONSULTA).join(",")}`);
    for (const v of data) encontradas.set(v.id, v);
  }
  return encontradas;
}

async function clienteVigente(id) {
  try {
    const { data } = await api("GET", `/api/v1/clientes/${id}`);
    return data.activo ? data : null;
  } catch (error) {
    if (error.status === 404) return null;
    throw error;
  }
}

/** La fila con lo guardado y los datos de hoy. Si el bulto ya no existe, quedan sus unidades. */
async function rearmarFila({ variante_id, presentacion_id, factor, ...escrito }, variante) {
  const fila = { ...escrito, variante, producto: variante.producto, presentacion: null };
  if (!presentacion_id) return fila;
  const bulto = (await presentaciones(variante_id)).find((p) => p.id === presentacion_id) || null;
  return { ...fila, presentacion: bulto, cantidadPresentacion: bulto ? escrito.cantidadPresentacion : null,
    cantidad: escrito.cantidadPresentacion * (bulto?.factor ?? factor) };
}

/**
 * Borrador de una pantalla con productos cargados, para crearEnvio (core/intenciones.js).
 * vista y clientes son funciones porque se crean después; antes espera lo que el formulario
 * necesita para completarse (las opciones de una lista, por ejemplo).
 */
export function borradorDeCarga({ nombre, revisar, items, form, vista, clientes = () => null, extra = [], antes = () => null, alPoner }) {
  return {
    nombre,
    revisar,
    leer: () => ({
      campos: leerCampos(form),
      cliente: clientes()?.cliente()?.id ?? null,
      items: [...items.values()].map((f) => ({ variante_id: f.variante.id, presentacion_id: f.presentacion?.id, factor: f.presentacion?.factor,
        cantidad: f.cantidad, cantidadPresentacion: f.cantidadPresentacion, escrito: f.escrito, ...Object.fromEntries(extra.map((k) => [k, f[k]])) })),
    }),
    async poner(guardado) {
      const [variantes, cliente] = await Promise.all([variantesPorId(guardado.items.map((i) => i.variante_id)),
        guardado.cliente && clientes() ? clienteVigente(guardado.cliente) : null, antes()]);
      const vigentes = guardado.items.filter((i) => variantes.has(i.variante_id));
      const filas = await Promise.all(vigentes.map((i) => rearmarFila(i, variantes.get(i.variante_id))));
      ponerCampos(form, guardado.campos);
      if (cliente) clientes().elegir(cliente);
      for (const fila of filas) {
        items.set(fila.variante.id, fila);
        vista().poner(fila);
      }
      alPoner(guardado);
      const quitados = guardado.items.length - filas.length;
      return [
        quitados ? `${quitados === 1 ? "Un producto ya no está disponible y se quitó" : `${quitados} productos ya no están disponibles y se quitaron`}.` : null,
        guardado.cliente && !cliente ? "El cliente ya no está disponible." : null,
      ].filter(Boolean);
    },
  };
}

/** Al lado del total: cuántos productos hay cargados, o que el importe se está calculando. */
export function resumirCarga(cantidad, calculando = false) {
  document.getElementById("resumen-carga").textContent = calculando ? " · calculando…"
    : cantidad ? ` · ${cantidad} ${cantidad === 1 ? "producto" : "productos"}` : "";
}

/** Avisa si quedó menos stock que lo reservado por pedidos (el movimiento ya se registró). */
export function avisarReservas(data) {
  const faltan = data?.reservas_comprometidas || [];
  if (!faltan.length) return;
  aviso(`Quedó menos stock que lo reservado por pedidos: ${faltan.map((v) => `${v.sku} (stock ${v.stock}, reservado ${v.reservado})`).join(", ")}. Reponé o liberá reservas.`, "error", 12000);
}
