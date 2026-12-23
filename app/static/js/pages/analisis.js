// Panel de análisis: cada bloque se carga por separado (cancelable) y respeta permisos:
// costos y márgenes solo llegan del servidor a quien puede verlos.
import { api } from "../core/api.js";
import { cargador, compartir } from "../core/carga.js";
import { consulta, dinero, dineroCorto, h, insignia, numero, puede, tabla } from "../core/formato.js";
import { barrasAgrupadas, barrasHorizontales, lineas } from "../core/graficos.js";
import { indicador, tablero, variacion } from "../core/indicadores.js";

const filtros = document.getElementById("filtros");
const verCostos = puede("productos.ver_costos");
const PAGOS = { efectivo: "Efectivo", debito: "Débito", credito: "Crédito", transferencia: "Transferencia", otro: "Otro", cuenta_corriente: "Cuenta corriente" };
const zonas = Object.fromEntries(["kpis", "evolucion", "rentabilidad", "categorias", "pagos", "ranking", "rotacion", "inventario", "reposicion"]
  .map((id) => [id, document.getElementById(id)])
  .filter(([, zona]) => zona) // la rentabilidad no está en la página de quien no ve costos
  .map(([id, zona]) => [id, cargador(zona)]));

function periodo() {
  const dias = Number(filtros.periodo.value);
  const hoy = new Date();
  const desde = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate() - (dias - 1));
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return { desde: iso(desde), hasta: iso(hoy) };
}

function cargarVentas() {
  const p = { ...periodo(), agrupar: filtros.agrupar.value };
  // La serie alimenta tres bloques: se pide una vez y los tres esperan la misma promesa.
  const datos = compartir((signal) => api("GET", `/api/v1/analisis/ventas?${consulta(p)}`, { signal }).then((r) => r.data));

  zonas.kpis(async (signal) => {
    const d = await datos(signal);
    const t = d.actual.totales;
    return tablero(indicador("dinero", dinero(t.importe_total), "Ventas del período", variacion(d.variaciones.importe_pct)), [
      indicador("ventas", numero(t.cantidad_ventas), "Ventas confirmadas", variacion(d.variaciones.ventas_pct)),
      indicador("ticket", dinero(t.ticket_promedio), "Ticket promedio", variacion(d.variaciones.ticket_pct)),
      ...(verCostos && t.margen !== undefined
        ? [indicador("margen", dinero(t.margen), `Margen bruto${t.margen_porcentaje ? ` (${t.margen_porcentaje.replace(".", ",")} %)` : ""}`, variacion(d.variaciones.margen_pct))]
        : []),
    ]);
  });

  zonas.evolucion(async (signal) => {
    const d = await datos(signal);
    const puntos = d.actual.puntos;
    const previos = d.anterior.puntos;
    if (!puntos.some((x) => Number(x.importe) > 0) && !previos.some((x) => Number(x.importe) > 0)) {
      return h("p", { class: "vacio", text: "No hubo ventas en estos períodos." });
    }
    // Por semana o por mes los dos períodos pueden no tener la misma cantidad de puntos: donde
    // falta uno no se inventa un cero, y si el anterior tiene más se muestran igual.
    const posiciones = Array.from({ length: Math.max(puntos.length, previos.length) }, (_, i) => i);
    return lineas({
      titulo: "Importe vendido",
      descripcion: `Período actual (línea llena) y anterior (línea punteada), por ${filtros.agrupar.selectedOptions[0].text.toLowerCase()}.`,
      etiquetas: posiciones.map((i) => puntos[i]?.etiqueta ?? `Ant. ${previos[i].etiqueta}`),
      series: [
        { nombre: "Período actual", valores: posiciones.map((i) => puntos[i]?.importe ?? null) },
        { nombre: "Período anterior", valores: posiciones.map((i) => previos[i]?.importe ?? null), etiquetas: previos.map((x) => x.etiqueta) },
      ],
      formato: dinero,
      formatoEje: dineroCorto,
    });
  });

  if (verCostos) {
    zonas.rentabilidad(async (signal) => {
      const d = await datos(signal);
      const puntos = d.actual.puntos;
      if (!puntos.some((x) => Number(x.importe) > 0)) return h("p", { class: "vacio", text: "No hubo ventas en el período." });
      return barrasAgrupadas({
        titulo: "Ventas vs. costo y margen",
        descripcion: "Costo de lo vendido al momento de cada venta.",
        etiquetas: puntos.map((x) => x.etiqueta),
        series: [
          { nombre: "Ventas", valores: puntos.map((x) => x.importe), color: 1 },
          { nombre: "Costo", valores: puntos.map((x) => x.costo), color: 2 },
          { nombre: "Margen bruto", valores: puntos.map((x) => x.margen), color: 3 },
        ],
        formato: dinero,
        formatoEje: dineroCorto,
      });
    });
  }
}

function cargarParticipacion() {
  const p = periodo();
  const datos = compartir((signal) => api("GET", `/api/v1/analisis/participacion?${consulta(p)}`, { signal }).then((r) => r.data));
  const pct = (v) => (v === null || v === undefined ? "" : `${v.replace(".", ",")} %`);
  zonas.categorias(async (signal) => {
    const d = await datos(signal);
    if (!d.por_categoria.length) return h("p", { class: "vacio", text: "Sin ventas en el período." });
    return barrasHorizontales({
      titulo: "Participación por categoría",
      descripcion: "Importe de las líneas vendidas, antes de descuentos.",
      items: d.por_categoria.map((c) => ({ etiqueta: c.categoria, valor: c.importe, detalle: pct(c.porcentaje) })),
      formato: dinero,
      columnaValor: "Importe",
    });
  });
  zonas.pagos(async (signal) => {
    const d = await datos(signal);
    if (!d.por_medio_pago.length) return h("p", { class: "vacio", text: "Sin ventas en el período." });
    return barrasHorizontales({
      titulo: "Participación por medio de pago",
      descripcion: "Total de cada venta, después de descuentos.",
      items: d.por_medio_pago.map((m) => ({ etiqueta: PAGOS[m.metodo_pago] || m.metodo_pago, valor: m.importe, detalle: pct(m.porcentaje), color: 3 })),
      formato: dinero,
      columnaValor: "Importe",
    });
  });
}

function cargarRanking() {
  const por = document.getElementById("a-ranking").value;
  zonas.ranking(async (signal) => {
    const { data } = await api("GET", `/api/v1/informes/mas-vendidos?${consulta({ ...periodo(), por, limite: 10 })}`, { signal });
    if (!data.productos.length) return h("p", { class: "vacio", text: "Sin ventas en el período." });
    const porUnidades = por === "unidades";
    return barrasHorizontales({
      titulo: `Top 10 por ${porUnidades ? "unidades" : "importe"}`,
      items: data.productos.map((x) => ({
        etiqueta: x.producto,
        valor: porUnidades ? String(x.unidades) : x.importe,
        detalle: porUnidades ? dinero(x.importe) : `${numero(x.unidades)} u.`,
      })),
      formato: porUnidades ? (v) => `${numero(v)} u.` : dinero,
      columnaValor: porUnidades ? "Unidades" : "Importe",
    });
  });
}

function cargarRotacion() {
  const dias = document.getElementById("a-dias").value;
  zonas.rotacion(async (signal) => {
    const { data } = await api("GET", `/api/v1/analisis/baja-rotacion?dias=${dias}&limite=15`, { signal });
    return [
      h("p", { class: "ayuda", text: `${numero(data.total)} producto(s) sin ventas en ${dias} días${data.total > data.items.length ? ` (se muestran ${data.items.length})` : ""}.` }),
      tabla([
        { titulo: "Producto", celda: (i) => h("span", {}, i.producto, h("br"), h("span", { class: "ayuda", text: i.sku })) },
        { titulo: "Stock", celda: (i) => numero(i.stock_actual), numero: true },
        { titulo: "Última venta", celda: (i) => (i.dias_sin_venta === null ? "Nunca" : `Hace ${i.dias_sin_venta} días`) },
        ...(verCostos ? [{ titulo: "Inmovilizado (costo)", celda: (i) => dinero(i.valor_costo), numero: true }] : []),
      ], data.items, { vacio: "Todo lo que tiene stock se vendió en el período. ¡Bien!" }),
    ];
  });
}

function cargarInventario() {
  zonas.inventario(async (signal) => {
    const { data } = await api("GET", "/api/v1/analisis/inventario", { signal });
    if (!data.categorias.length) return h("p", { class: "vacio", text: "Todavía no hay productos." });
    return barrasHorizontales({
      titulo: verCostos ? "Valor del inventario a costo" : "Unidades en stock",
      descripcion: verCostos ? "Stock actual por su precio de compra." : "Stock actual en unidades.",
      items: data.categorias.map((c) => ({
        etiqueta: c.categoria,
        valor: verCostos ? c.valor_costo : String(c.unidades),
        detalle: [c.agotadas ? `${c.agotadas} agotada(s)` : "", c.stock_bajo ? `${c.stock_bajo} con stock bajo` : ""].filter(Boolean).join(", "),
        color: 4,
      })),
      formato: verCostos ? dinero : (v) => `${numero(v)} u.`,
      columnaValor: verCostos ? "Valor a costo" : "Unidades",
    });
  });
  zonas.reposicion(async (signal) => {
    const { data, meta } = await api("GET", "/api/v1/alertas?por_pagina=10", { signal });
    return [
      tabla([
        { titulo: "Producto", celda: (a) => h("span", {}, a.producto, h("br"), h("span", { class: "ayuda", text: a.sku })) },
        { titulo: "Estado", celda: (a) => insignia(a.estado) },
        { titulo: "Stock", celda: (a) => `${numero(a.stock_actual)} / mín. ${numero(a.stock_minimo)}`, numero: true },
        { titulo: "Reponer", celda: (a) => (a.reposicion_sugerida ? numero(a.reposicion_sugerida) : "—"), numero: true },
        { titulo: "Proveedor", celda: (a) => a.proveedores?.join(", ") || "—" },
      ], data, { vacio: "No hay productos agotados ni con stock bajo." }),
      meta.total > data.length ? h("p", { class: "ayuda", text: `Y ${meta.total - data.length} más (ver Inicio o Informes).` }) : null,
    ].filter(Boolean);
  });
}

function todo() {
  cargarVentas();
  cargarParticipacion();
  cargarRanking();
}

filtros.addEventListener("change", (e) => {
  if (e.target.name === "periodo" && filtros.periodo.value === "365" && filtros.agrupar.value === "dia") filtros.agrupar.value = "mes";
  todo();
});
filtros.addEventListener("submit", (e) => e.preventDefault());
document.getElementById("a-ranking").addEventListener("change", cargarRanking);
document.getElementById("a-dias").addEventListener("change", cargarRotacion);
todo();
cargarRotacion();
cargarInventario();
