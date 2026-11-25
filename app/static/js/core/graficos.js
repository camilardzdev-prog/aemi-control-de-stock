// Gráficos SVG propios (sin librerías externas, compatibles con la CSP estricta).
//
// - Cada gráfico es un <figure> con título, descripción breve (lectores de pantalla) y una
//   tabla con los valores exactos en "Ver datos": la información nunca depende solo del color.
// - Los colores salen de clases CSS (app.css), así respetan el tema y no hay estilos en línea.
// - Los valores llegan como texto decimal exacto desde el servidor; Number() se usa SOLO para
//   calcular posiciones en pantalla, nunca para mostrar importes (eso lo hace formato.dinero).
// - Se adaptan al ancho (viewBox) y no generan scroll horizontal en 375 px.
const NS = "http://www.w3.org/2000/svg";
let contador = 0;

function s(etiqueta, atributos = {}, ...hijos) {
  const el = document.createElementNS(NS, etiqueta);
  for (const [k, v] of Object.entries(atributos)) if (v !== null && v !== undefined) el.setAttribute(k, v);
  for (const hijo of hijos.flat()) if (hijo) el.append(hijo instanceof Node ? hijo : document.createTextNode(String(hijo)));
  return el;
}

function h(etiqueta, atributos = {}, ...hijos) {
  const el = document.createElement(etiqueta);
  for (const [k, v] of Object.entries(atributos)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "text") el.textContent = v;
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const hijo of hijos.flat()) if (hijo) el.append(hijo instanceof Node ? hijo : document.createTextNode(String(hijo)));
  return el;
}

const compacto = new Intl.NumberFormat("es-AR", { notation: "compact", maximumFractionDigits: 1 });
const num = (v) => (v === null || v === undefined || v === "" ? 0 : Number(v));

/** Escala "linda" para el eje: 0 .. máximo redondeado hacia arriba. */
function escala(maximo) {
  if (maximo <= 0) return 1;
  const potencia = 10 ** Math.floor(Math.log10(maximo));
  const paso = [1, 2, 2.5, 5, 10].find((p) => p * potencia * 4 >= maximo) * potencia;
  return paso * 4;
}

function tablaDatos(columnas, filas) {
  return h("details", { class: "grafico-datos" },
    h("summary", { text: "Ver datos" }),
    h("div", { class: "tabla-contenedor" },
      h("table", { class: "tabla" },
        h("thead", {}, h("tr", {}, columnas.map((c) => h("th", { scope: "col", class: c.numero ? "numero" : null, text: c.titulo })))),
        h("tbody", {}, filas.map((f) => h("tr", {}, columnas.map((c) => h("td", { class: c.numero ? "numero" : null, text: c.valor(f) }))))))));
}

function figura(titulo, descripcion, svg, leyenda, tabla) {
  const id = `graf-${++contador}`;
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-labelledby", `${id}-t ${id}-d`);
  svg.prepend(s("title", { id: `${id}-t` }, titulo), s("desc", { id: `${id}-d` }, descripcion));
  return h("figure", { class: "grafico" },
    h("figcaption", {}, h("strong", { text: titulo }), descripcion ? h("span", { class: "ayuda", text: ` ${descripcion}` }) : null),
    leyenda, svg, tabla);
}

function leyenda(series) {
  return h("ul", { class: "grafico-leyenda", "aria-hidden": "true" },
    series.map((serie, i) => h("li", {}, h("span", { class: `marca serie-${serie.color ?? i + 1}` }), serie.nombre)));
}

/**
 * Líneas (series temporales). series: [{nombre, valores: [texto], color?}] alineadas con etiquetas.
 * formato: (valorTexto) => texto para mostrar (por ejemplo dinero).
 */
export function lineas({ titulo, descripcion = "", etiquetas, series, formato }) {
  const ancho = 640, alto = 260, mi = 52, md = 12, ms = 12, mb = 32;
  const maximo = escala(Math.max(0, ...series.flatMap((se) => se.valores.map(num))));
  const x = (i) => mi + (etiquetas.length <= 1 ? (ancho - mi - md) / 2 : (i * (ancho - mi - md)) / (etiquetas.length - 1));
  const y = (v) => ms + (alto - ms - mb) * (1 - num(v) / maximo);
  const svg = s("svg", { viewBox: `0 0 ${ancho} ${alto}`, class: "grafico-svg", preserveAspectRatio: "xMidYMid meet" });
  for (let k = 0; k <= 4; k += 1) {
    const valor = (maximo * k) / 4;
    svg.append(s("line", { x1: mi, x2: ancho - md, y1: y(valor), y2: y(valor), class: "grafico-grilla" }),
      s("text", { x: mi - 6, y: y(valor) + 4, class: "grafico-eje", "text-anchor": "end" }, compacto.format(valor)));
  }
  const cada = Math.max(1, Math.ceil(etiquetas.length / 8)); // como mucho ~8 etiquetas legibles
  etiquetas.forEach((et, i) => {
    if (i % cada === 0 || i === etiquetas.length - 1) {
      svg.append(s("text", { x: x(i), y: alto - 10, class: "grafico-eje", "text-anchor": "middle" }, et));
    }
  });
  series.forEach((serie, n) => {
    const color = serie.color ?? n + 1;
    svg.append(s("polyline", { points: serie.valores.map((v, i) => `${x(i)},${y(v)}`).join(" "), class: `grafico-linea serie-${color}` }));
    serie.valores.forEach((v, i) => svg.append(s("circle", { cx: x(i), cy: y(v), r: 3, class: `grafico-punto serie-${color}` },
      s("title", {}, `${serie.nombre} · ${etiquetas[i]}: ${formato(v)}`))));
  });
  const tabla = tablaDatos(
    [{ titulo: "Período", valor: (f) => f.etiqueta }, ...series.map((serie, n) => ({ titulo: serie.nombre, numero: true, valor: (f) => formato(f.valores[n]) }))],
    etiquetas.map((etiqueta, i) => ({ etiqueta, valores: series.map((serie) => serie.valores[i]) })),
  );
  return figura(titulo, descripcion, svg, leyenda(series), tabla);
}

/** Barras agrupadas verticales (por ejemplo ventas, costo y margen por período). */
export function barrasAgrupadas({ titulo, descripcion = "", etiquetas, series, formato }) {
  const ancho = 640, alto = 260, mi = 52, md = 8, ms = 12, mb = 32;
  const valores = series.flatMap((se) => se.valores.map(num));
  const maximo = escala(Math.max(0, ...valores));
  const minimo = Math.min(0, ...valores); // un margen negativo se dibuja hacia abajo
  const rango = maximo - minimo || 1;
  const y = (v) => ms + (alto - ms - mb) * ((maximo - num(v)) / rango);
  const grupo = (ancho - mi - md) / Math.max(etiquetas.length, 1);
  const barra = Math.max(2, (grupo * 0.8) / series.length);
  const svg = s("svg", { viewBox: `0 0 ${ancho} ${alto}`, class: "grafico-svg" });
  for (let k = 0; k <= 4; k += 1) {
    const valor = minimo + (rango * k) / 4;
    svg.append(s("line", { x1: mi, x2: ancho - md, y1: y(valor), y2: y(valor), class: "grafico-grilla" }),
      s("text", { x: mi - 6, y: y(valor) + 4, class: "grafico-eje", "text-anchor": "end" }, compacto.format(valor)));
  }
  const cada = Math.max(1, Math.ceil(etiquetas.length / 8));
  etiquetas.forEach((et, i) => {
    const x0 = mi + i * grupo + grupo * 0.1;
    series.forEach((serie, n) => {
      const v = num(serie.valores[i]);
      const arriba = Math.min(y(v), y(0));
      svg.append(s("rect", { x: x0 + n * barra, y: arriba, width: barra - 1, height: Math.max(1, Math.abs(y(v) - y(0))), class: `grafico-barra serie-${serie.color ?? n + 1}` },
        s("title", {}, `${serie.nombre} · ${et}: ${formato(serie.valores[i])}`)));
    });
    if (i % cada === 0) svg.append(s("text", { x: x0 + (barra * series.length) / 2, y: alto - 10, class: "grafico-eje", "text-anchor": "middle" }, et));
  });
  const tabla = tablaDatos(
    [{ titulo: "Período", valor: (f) => f.etiqueta }, ...series.map((serie, n) => ({ titulo: serie.nombre, numero: true, valor: (f) => formato(f.valores[n]) }))],
    etiquetas.map((etiqueta, i) => ({ etiqueta, valores: series.map((serie) => serie.valores[i]) })),
  );
  return figura(titulo, descripcion, svg, leyenda(series), tabla);
}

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
  const tabla = tablaDatos(
    [{ titulo: "Concepto", valor: (f) => f.etiqueta }, { titulo: columnaValor, numero: true, valor: (f) => formato(f.valor) }, { titulo: "Detalle", valor: (f) => f.detalle || "—" }],
    items,
  );
  return h("figure", { class: "grafico" },
    h("figcaption", { id: `${id}-t` }, h("strong", { text: titulo }), descripcion ? h("span", { class: "ayuda", text: ` ${descripcion}` }) : null),
    lista, tabla);
}
