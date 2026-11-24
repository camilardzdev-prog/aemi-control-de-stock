import { api } from "../core/api.js";
import { atributosTexto, dinero, fechaHora, h, insignia, numero, tabla } from "../core/formato.js";
import { aviso } from "../core/ui.js";

function kpi(valor, etiqueta, extra) {
  return h("div", { class: "tarjeta kpi" },
    h("div", {}, h("div", { class: "kpi-valor", text: valor }), h("div", { class: "kpi-etiqueta", text: etiqueta }), extra || null));
}

function variacion(pct) {
  if (pct === null || pct === undefined) return h("div", { class: "kpi-variacion ayuda", text: "Sin período anterior para comparar" });
  const n = Number(pct);
  return h("div", { class: `kpi-variacion ${n >= 0 ? "positivo" : "negativo"}`, text: `${n >= 0 ? "▲" : "▼"} ${Math.abs(n)}% vs. período anterior` });
}

function grafico(serie) {
  const ns = "http://www.w3.org/2000/svg";
  const ancho = 640, alto = 220, margen = 28;
  const valores = serie.map((p) => Number(p.importe_total));
  const maximo = Math.max(...valores, 1);
  const x = (i) => margen + (i * (ancho - margen * 2)) / Math.max(serie.length - 1, 1);
  const y = (v) => alto - margen - (v / maximo) * (alto - margen * 2);
  const puntos = valores.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${ancho} ${alto}`);
  svg.setAttribute("class", "grafico");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Ventas por día. Máximo diario: ${dinero(maximo)}.`);
  const defs = document.createElementNS(ns, "defs");
  const grad = document.createElementNS(ns, "linearGradient");
  grad.setAttribute("id", "degradado-area"); grad.setAttribute("x1", "0"); grad.setAttribute("x2", "0"); grad.setAttribute("y1", "0"); grad.setAttribute("y2", "1");
  for (const [offset, opacidad] of [["0", "0.35"], ["1", "0"]]) {
    const stop = document.createElementNS(ns, "stop");
    stop.setAttribute("offset", offset); stop.setAttribute("stop-color", "#b68ae6"); stop.setAttribute("stop-opacity", opacidad);
    grad.append(stop);
  }
  defs.append(grad); svg.append(defs);
  const eje = document.createElementNS(ns, "line");
  eje.setAttribute("class", "eje"); eje.setAttribute("x1", margen); eje.setAttribute("x2", ancho - margen); eje.setAttribute("y1", alto - margen); eje.setAttribute("y2", alto - margen);
  svg.append(eje);
  const area = document.createElementNS(ns, "polygon");
  area.setAttribute("class", "area");
  area.setAttribute("points", `${x(0)},${alto - margen} ${puntos} ${x(serie.length - 1)},${alto - margen}`);
  const linea = document.createElementNS(ns, "polyline");
  linea.setAttribute("class", "linea"); linea.setAttribute("points", puntos);
  svg.append(area, linea);
  for (const i of [0, Math.floor((serie.length - 1) / 2), serie.length - 1]) {
    const t = document.createElementNS(ns, "text");
    t.setAttribute("x", x(i)); t.setAttribute("y", alto - 8); t.setAttribute("text-anchor", "middle");
    const [, mes, dia] = serie[i].fecha.split("-");
    t.textContent = `${dia}/${mes}`;
    svg.append(t);
  }
  return svg;
}

async function cargar() {
  try {
    const { data: d } = await api("GET", "/api/v1/dashboard");
    const kpis = document.getElementById("kpis");
    kpis.append(
      kpi(numero(d.stock.productos_activos), "Productos activos"),
      kpi(numero(d.stock.unidades_disponibles), "Unidades disponibles"),
      kpi(numero(d.stock.variantes_stock_bajo), "Con stock bajo"),
      kpi(numero(d.stock.variantes_agotadas), "Agotados"),
    );
    if (d.stock.valor_inventario_costo !== undefined) kpis.append(kpi(dinero(d.stock.valor_inventario_costo), "Valor del inventario (costo)"));
    if (d.ventas) {
      kpis.append(kpi(dinero(d.ventas.importe_total), `Ventas (${d.ventas.cantidad_ventas})`, variacion(d.ventas.variacion_importe_pct)));
      document.getElementById("ventas-total").textContent = `Ticket promedio ${dinero(d.ventas.ticket_promedio)}`;
      document.getElementById("grafico").append(grafico(d.ventas.serie));
      document.getElementById("vendidos").append(tabla(
        [
          { titulo: "Producto", celda: (p) => p.producto },
          { titulo: "Unidades", celda: (p) => numero(p.unidades), numero: true },
          { titulo: "Importe", celda: (p) => dinero(p.importe), numero: true },
        ],
        d.mas_vendidos,
        { vacio: "Todavía no hay ventas en este período." },
      ));
    }
    const alertas = d.alertas.primeras;
    document.getElementById("alertas").append(alertas.length
      ? h("ul", { class: "lista" }, alertas.map((a) => h("li", {},
          h("div", {}, h("div", { text: a.producto }), h("div", { class: "ayuda", text: [a.sku, atributosTexto(a.atributos)].filter(Boolean).join(" · ") })),
          h("div", { class: "acciones" }, h("span", { class: "ayuda", text: `${a.stock_actual} u.` }), insignia(a.estado)))))
      : h("p", { class: "vacio", text: "No hay productos agotados ni con stock bajo." }));
    if (d.ultimos_movimientos) {
      document.getElementById("bloque-movimientos").hidden = false;
      document.getElementById("movimientos").append(tabla(
        [
          { titulo: "Fecha", celda: (m) => fechaHora(m.fecha) },
          { titulo: "Tipo", celda: (m) => m.tipo_etiqueta },
          { titulo: "Producto", celda: (m) => m.producto.nombre },
          { titulo: "Cant.", celda: (m) => (m.cantidad_con_signo > 0 ? "+" : "") + m.cantidad_con_signo, numero: true },
        ],
        d.ultimos_movimientos,
        { vacio: "Todavía no hay movimientos." },
      ));
    }
  } catch (error) {
    aviso(error.message, "error");
  } finally {
    document.getElementById("kpis").setAttribute("aria-busy", "false");
  }
}

cargar();
