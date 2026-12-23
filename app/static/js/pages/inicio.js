// Inicio: un solo pedido arma todo el tablero y cada bloque muestra su propio estado (cargando,
// vacío o error). El servidor manda solo los bloques que permite el rol.
import { api } from "../core/api.js";
import { cargador, compartir } from "../core/carga.js";
import { atributosTexto, dinero, dineroCorto, fechaHora, h, insignia, numero, tabla } from "../core/formato.js";
import { lineas } from "../core/graficos.js";
import { indicador, tablero, variacion } from "../core/indicadores.js";

const periodo = document.getElementById("i-periodo"); // solo existe si el rol ve ventas
const zonas = Object.fromEntries(["kpis", "grafico", "vendidos", "alertas", "movimientos"]
  .map((id) => [id, document.getElementById(id)])
  .filter(([, zona]) => zona)
  .map(([id, zona]) => [id, cargador(zona)]));

function indicadores({ stock, ventas }) {
  const unidades = indicador("unidades", numero(stock.unidades_disponibles), "Unidades disponibles");
  const productos = indicador("producto", numero(stock.productos_activos), "Productos activos");
  const secundarios = [
    indicador("alerta", numero(stock.variantes_stock_bajo), "Con stock bajo"),
    indicador("agotado", numero(stock.variantes_agotadas), "Agotados"),
  ];
  if (stock.valor_inventario_costo !== undefined) secundarios.push(indicador("inventario", dinero(stock.valor_inventario_costo), "Valor del inventario (costo)"));
  if (!ventas) return tablero(unidades, [productos, ...secundarios]);
  return tablero(
    indicador("dinero", dinero(ventas.importe_total), `Ventas · ${periodo.selectedOptions[0].text.toLowerCase()}`, [
      variacion(ventas.variacion_importe_pct),
      h("div", { class: "kpi-comparacion", text: `${numero(ventas.cantidad_ventas)} venta(s) · ticket promedio ${dinero(ventas.ticket_promedio)}` }),
    ]),
    [productos, unidades, ...secundarios]);
}

function graficoVentas({ ventas }) {
  const { serie, serie_anterior: anterior } = ventas;
  if (![...serie, ...anterior].some((p) => p.cantidad_ventas)) return h("p", { class: "vacio", text: "Todavía no hay ventas en estos períodos." });
  const etiquetas = (puntos) => puntos.map((p) => p.fecha.split("-").slice(1).reverse().join("/"));
  const importes = (puntos) => puntos.map((p) => p.importe_total);
  return lineas({
    titulo: "Importe vendido por día",
    descripcion: "Período actual (línea llena) y anterior (línea punteada).",
    etiquetas: etiquetas(serie),
    series: [
      { nombre: "Período actual", valores: importes(serie) },
      { nombre: "Período anterior", valores: importes(anterior), etiquetas: etiquetas(anterior) },
    ],
    formato: dinero,
    formatoEje: dineroCorto,
  });
}

function masVendidos({ mas_vendidos: productos }) {
  return tabla([
    { titulo: "Producto", celda: (p) => p.producto },
    { titulo: "Unidades", celda: (p) => numero(p.unidades), numero: true },
    { titulo: "Importe", celda: (p) => dinero(p.importe), numero: true },
  ], productos, { vacio: "Todavía no hay ventas en este período." });
}

function alertasStock({ alertas }) {
  if (!alertas.primeras.length) return h("p", { class: "vacio", text: "No hay productos agotados ni con stock bajo." });
  return h("ul", { class: "lista" }, alertas.primeras.map((a) => h("li", {},
    h("div", {}, h("div", { text: a.producto }), h("div", { class: "ayuda", text: [a.sku, atributosTexto(a.atributos)].filter(Boolean).join(" · ") })),
    h("div", { class: "acciones" }, h("span", { class: "ayuda", text: `${a.stock_actual} u.` }), insignia(a.estado)))));
}

function ultimosMovimientos({ ultimos_movimientos: movimientos }) {
  return tabla([
    { titulo: "Fecha", celda: (m) => fechaHora(m.fecha) },
    { titulo: "Tipo", celda: (m) => m.tipo_etiqueta },
    { titulo: "Producto", celda: (m) => m.producto.nombre },
    { titulo: "Cant.", celda: (m) => (m.cantidad_con_signo > 0 ? "+" : "") + m.cantidad_con_signo, numero: true },
  ], movimientos, { vacio: "Todavía no hay movimientos." });
}

function cargar() {
  const dias = periodo?.value || 30;
  const datos = compartir((signal) => api("GET", `/api/v1/dashboard?dias=${dias}`, { signal }).then((r) => r.data));
  const bloques = { kpis: indicadores, grafico: graficoVentas, vendidos: masVendidos, alertas: alertasStock, movimientos: ultimosMovimientos };
  for (const [id, zona] of Object.entries(zonas)) zona(async (signal) => bloques[id](await datos(signal)));
}

periodo?.addEventListener("change", cargar);
cargar();
