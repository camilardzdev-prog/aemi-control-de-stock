// Gráficos propios (sin librerías externas, compatibles con la CSP estricta).
//
// - Cada gráfico es un <figure> con título, descripción y una tabla con los valores exactos en
//   "Ver datos". Las series se distinguen también por el trazo o la trama, no solo por el color.
// - Al pasar el mouse, tocar o recorrer con las flechas se ve el valor exacto de cada período.
// - Los colores salen de clases CSS (graficos.css): no hay estilos en línea en el HTML.
// - Los valores llegan como texto decimal exacto desde el servidor; Number() se usa SOLO para
//   calcular posiciones en pantalla, nunca para mostrar importes (eso lo hace formato.dinero).
// - Se dibujan al ancho real del contenedor: el texto no se achica en el celular.
import { h, tabla } from "./formato.js";

const NS = "http://www.w3.org/2000/svg";
const MARGEN = { izquierdo: 68, derecho: 12, superior: 12, inferior: 30 };
const ALTO = 260;
let contador = 0;

function s(etiqueta, atributos = {}, ...hijos) {
  const el = document.createElementNS(NS, etiqueta);
  for (const [k, v] of Object.entries(atributos)) if (v !== null && v !== undefined) el.setAttribute(k, v);
  el.append(...hijos.flat().filter(Boolean));
  return el;
}

const num = (v) => Number(v || 0);
const hayDato = (v) => v !== null && v !== undefined;

/** Marcas "lindas" del eje, con el cero siempre incluido: un margen negativo baja del cero. */
export function marcasEje(valores) {
  const maximo = Math.max(0, ...valores);
  const minimo = Math.min(0, ...valores);
  if (maximo === minimo) return [0, 1];
  const bruto = (maximo - minimo) / 4;
  const potencia = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 2.5, 5, 10].find((p) => p * potencia >= bruto) * potencia;
  const marcas = [];
  for (let k = Math.floor(minimo / paso); k <= Math.ceil(maximo / paso); k += 1) marcas.push(k * paso);
  return marcas;
}

function tablaDatos(columnas, filas) {
  return h("details", { class: "grafico-datos" }, h("summary", { text: "Ver datos" }), tabla(columnas, filas));
}

function titular(id, titulo, descripcion) {
  return h("figcaption", { id }, h("strong", { text: titulo }), descripcion ? h("span", { class: "ayuda", text: ` ${descripcion}` }) : null);
}

/** Muestra de la serie para la leyenda y el detalle: repite su trazo o su trama. */
function muestra(tipo, color) {
  return s("svg", { class: "grafico-muestra", viewBox: "0 0 24 12", "aria-hidden": "true" },
    tipo === "lineas"
      ? s("line", { x1: 1, x2: 23, y1: 6, y2: 6, class: `grafico-linea serie-${color}` })
      : s("rect", { x: 5, y: 1, width: 14, height: 10, class: `grafico-barra serie-${color}` }));
}

function dibujarLineas(svg, { visibles, x, y, base }) {
  for (const serie of visibles) {
    // Un período sin dato corta la línea: no se dibuja como si fuera cero.
    let trazo = "";
    serie.valores.forEach((v, i) => {
      if (hayDato(v)) trazo += `${i > 0 && hayDato(serie.valores[i - 1]) ? "L" : "M"}${x(i)},${y(v)}`;
    });
    const ultimo = serie.valores.findLastIndex(hayDato);
    if (serie.color === 1 && ultimo > 0) {
      svg.append(s("path", { d: `${trazo}L${x(ultimo)},${base}L${x(0)},${base}Z`, class: "grafico-area" }));
    }
    svg.append(s("path", { d: trazo, class: `grafico-linea serie-${serie.color}` }));
    if (serie.valores.length <= 31) {
      serie.valores.forEach((v, i) => {
        if (hayDato(v)) svg.append(s("circle", { cx: x(i), cy: y(v), r: 2.5, class: `grafico-punto serie-${serie.color}` }));
      });
    }
  }
}

function dibujarBarras(svg, { visibles, x, y, base, paso }) {
  const ancho = Math.max(1.5, (paso * 0.8) / visibles.length);
  visibles.forEach((serie, n) => serie.valores.forEach((v, i) => {
    const inicio = x(i) - (ancho * visibles.length) / 2 + n * ancho;
    svg.append(s("rect", { x: inicio, y: Math.min(y(v), base), width: Math.max(1, ancho - 1), height: Math.max(1, Math.abs(y(v) - base)), class: `grafico-barra serie-${serie.color}` }));
  }));
}

/**
 * Gráfico por período. series: [{nombre, valores: [texto|null], color?, etiquetas?}] alineadas
 * con etiquetas. formato: texto exacto; formatoEje: versión corta para el eje.
 */
function porPeriodo(tipo, { titulo, descripcion = "", etiquetas, series: originales, formato, formatoEje = formato }) {
  const id = `graf-${++contador}`;
  const series = originales.map((serie, n) => ({ color: n + 1, ...serie, visible: true }));
  const total = etiquetas.length;
  const lienzo = h("div", { class: "grafico-lienzo", tabindex: 0, role: "slider", "aria-labelledby": id, "aria-describedby": `${id}-uso`,
    "aria-orientation": "horizontal", "aria-valuemin": 1, "aria-valuemax": total, "aria-valuenow": total });
  const detalle = h("div", { class: "grafico-detalle", "aria-hidden": "true", hidden: true });
  let elegido = null;
  let escala = null;

  const nombreDe = (serie, i) => (serie.etiquetas?.[i] ? `${serie.nombre} (${serie.etiquetas[i]})` : serie.nombre);
  const valorDe = (serie, i) => (hayDato(serie.valores[i]) ? formato(serie.valores[i]) : "sin dato");
  const describir = (i) => `${etiquetas[i]}: ${series.filter((se) => se.visible).map((se) => `${nombreDe(se, i)} ${valorDe(se, i)}`).join("; ")}`;

  function dibujar() {
    const ancho = lienzo.clientWidth;
    if (!ancho) return;
    const visibles = series.filter((serie) => serie.visible);
    const marcas = marcasEje(visibles.flatMap((serie) => serie.valores.filter(hayDato).map(num)));
    const [piso, techo] = [marcas[0], marcas.at(-1)];
    const util = ancho - MARGEN.izquierdo - MARGEN.derecho;
    const paso = tipo === "barras" ? util / total : util / Math.max(total - 1, 1);
    const x = (i) => MARGEN.izquierdo + (tipo === "barras" ? (i + 0.5) * paso : total === 1 ? util / 2 : i * paso);
    const y = (v) => MARGEN.superior + (ALTO - MARGEN.superior - MARGEN.inferior) * ((techo - num(v)) / (techo - piso));
    const svg = s("svg", { viewBox: `0 0 ${ancho} ${ALTO}`, class: "grafico-svg", "aria-hidden": "true" });
    for (const marca of marcas) {
      svg.append(
        s("line", { x1: MARGEN.izquierdo, x2: ancho - MARGEN.derecho, y1: y(marca), y2: y(marca), class: marca === 0 ? "grafico-base" : "grafico-grilla" }),
        s("text", { x: MARGEN.izquierdo - 8, y: y(marca) + 4, class: "grafico-eje", "text-anchor": "end" }, formatoEje(marca)));
    }
    // Las etiquetas se cuentan desde la última, que siempre se ve; el resto, las que entren.
    const cada = Math.ceil(total / Math.max(1, Math.floor(util / 76)));
    etiquetas.forEach((etiqueta, i) => {
      if ((total - 1 - i) % cada) return;
      const alBorde = tipo === "lineas" && i === total - 1 && total > 1;
      svg.append(s("text", { x: alBorde ? ancho - 2 : x(i), y: ALTO - 8, class: "grafico-eje", "text-anchor": alBorde ? "end" : "middle" }, etiqueta));
    });
    escala = { ancho, paso, x, y };
    (tipo === "barras" ? dibujarBarras : dibujarLineas)(svg, { visibles, x, y, base: y(0), paso });
    lienzo.querySelector("svg")?.remove();
    lienzo.prepend(svg);
    if (elegido !== null) elegir(elegido);
  }

  function elegir(i) {
    if (!escala) return;
    elegido = Math.min(total - 1, Math.max(0, i));
    lienzo.setAttribute("aria-valuenow", elegido + 1);
    lienzo.setAttribute("aria-valuetext", describir(elegido));
    const svg = lienzo.querySelector("svg");
    svg.querySelector(".grafico-guia")?.remove();
    const centro = escala.x(elegido);
    const visibles = series.filter((serie) => serie.visible);
    svg.append(s("g", { class: "grafico-guia" },
      s("line", { x1: centro, x2: centro, y1: MARGEN.superior, y2: ALTO - MARGEN.inferior }),
      tipo === "lineas" ? visibles.filter((serie) => hayDato(serie.valores[elegido])).map((serie) =>
        s("circle", { cx: centro, cy: escala.y(serie.valores[elegido]), r: 5, class: `serie-${serie.color}` })) : []));
    detalle.replaceChildren(h("strong", { text: etiquetas[elegido] }), ...visibles.map((serie) =>
      h("div", {}, muestra(tipo, serie.color), h("span", { text: nombreDe(serie, elegido) }), h("b", { text: valorDe(serie, elegido) }))));
    detalle.hidden = false;
    // Al costado del punto, del lado que tenga lugar, y siempre dentro del gráfico.
    const propio = detalle.offsetWidth;
    const deseado = centro > escala.ancho / 2 ? centro - propio - 14 : centro + 14;
    detalle.style.left = `${Math.max(0, Math.min(escala.ancho - propio, deseado))}px`;
  }

  function soltar() {
    elegido = null;
    detalle.hidden = true;
    lienzo.querySelector(".grafico-guia")?.remove();
  }

  const senalar = (e) => {
    if (!escala) return;
    const dentro = e.clientX - lienzo.getBoundingClientRect().left - MARGEN.izquierdo;
    elegir(tipo === "barras" ? Math.floor(dentro / escala.paso) : Math.round(dentro / escala.paso));
  };
  lienzo.addEventListener("pointermove", senalar);
  lienzo.addEventListener("pointerdown", senalar);
  lienzo.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse" && document.activeElement !== lienzo) soltar(); });
  lienzo.addEventListener("focus", () => { if (elegido === null) elegir(total - 1); });
  lienzo.addEventListener("blur", soltar);
  lienzo.addEventListener("keydown", (e) => {
    const actual = elegido ?? total - 1;
    const destino = { ArrowLeft: actual - 1, ArrowDown: actual - 1, ArrowRight: actual + 1, ArrowUp: actual + 1, Home: 0, End: total - 1 }[e.key];
    if (e.key === "Escape") soltar();
    if (destino === undefined) return;
    e.preventDefault();
    elegir(destino);
  });

  const botones = series.map((serie) => h("button", { type: "button", class: "grafico-serie", "aria-pressed": "true",
    onclick: () => {
      serie.visible = !serie.visible;
      if (!series.some((otra) => otra.visible)) serie.visible = true; // siempre queda una a la vista
      series.forEach((otra, n) => botones[n].setAttribute("aria-pressed", String(otra.visible)));
      lienzo.setAttribute("aria-valuetext", describir(elegido ?? total - 1));
      dibujar();
    } }, muestra(tipo, serie.color), serie.nombre));

  lienzo.setAttribute("aria-valuetext", describir(total - 1));
  lienzo.append(detalle);
  new ResizeObserver(dibujar).observe(lienzo);
  return h("figure", { class: "grafico" },
    titular(id, titulo, descripcion),
    series.length > 1 ? h("div", { class: "grafico-leyenda", role: "group", "aria-label": "Series a la vista" }, botones) : null,
    lienzo,
    h("p", { class: "sr-solo", id: `${id}-uso`, text: "Usá las flechas para recorrer los períodos. Los mismos valores están en Ver datos." }),
    tablaDatos(
      [{ titulo: "Período", celda: (i) => etiquetas[i] }, ...series.map((serie) => ({ titulo: serie.nombre, numero: true, celda: (i) => valorDe(serie, i) }))],
      etiquetas.map((_, i) => i)));
}

/** Líneas: evolución de una o más series en el tiempo. */
export const lineas = (opciones) => porPeriodo("lineas", opciones);

/** Barras agrupadas verticales (por ejemplo ventas, costo y margen por período). */
export const barrasAgrupadas = (opciones) => porPeriodo("barras", opciones);

/**
 * Barras horizontales (participación y rankings): items [{etiqueta, valor, detalle?}].
 * Se arman con HTML + CSS Grid (no SVG) para que el texto siga legible en columnas angostas
 * y en 375 px. El largo de cada barra se asigna con CSSOM (el.style.width), que la CSP
 * estricta permite: no hay atributos style en el HTML.
 */
export function barrasHorizontales({ titulo, descripcion = "", items, formato, color = 1, columnaValor = "Valor" }) {
  const maximo = Math.max(0, ...items.map((it) => num(it.valor))) || 1;
  const id = `graf-${++contador}`;
  const lista = h("ol", { class: "barras-h", role: "list", "aria-labelledby": `${id}-t` },
    items.map((it) => {
      const relleno = h("span", { class: `barras-h-relleno serie-${it.color ?? color}` });
      relleno.style.width = `${Math.max(0.5, (num(it.valor) / maximo) * 100)}%`;
      return h("li", { class: "barras-h-fila" },
        h("span", { class: "barras-h-etiqueta", text: it.etiqueta }),
        h("span", { class: "barras-h-pista", "aria-hidden": "true" }, relleno),
        h("span", { class: "barras-h-valor", text: `${formato(it.valor)}${it.detalle ? ` · ${it.detalle}` : ""}` }));
    }));
  const datos = tablaDatos(
    [{ titulo: "Concepto", celda: (f) => f.etiqueta }, { titulo: columnaValor, numero: true, celda: (f) => formato(f.valor) }, { titulo: "Detalle", celda: (f) => f.detalle || "—" }],
    items,
  );
  return h("figure", { class: "grafico" },
    titular(`${id}-t`, titulo, descripcion),
    lista, datos);
}
