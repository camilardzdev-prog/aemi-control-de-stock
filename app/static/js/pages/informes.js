import { api } from "../core/api.js";
import { consulta, dinero, h, numero, puede, tabla } from "../core/formato.js";
import { categorias } from "../core/cache.js";
import { cargador } from "../core/carga.js";

const filtros = document.getElementById("filtros");

function parametros() {
  const { desde, hasta, categoria_id } = Object.fromEntries(new FormData(filtros));
  return { desde, hasta, categoria_id };
}

function kpi(valor, etiqueta) {
  return h("div", { class: "tarjeta kpi" }, h("div", {}, h("div", { class: "kpi-valor", text: valor }), h("div", { class: "kpi-etiqueta", text: etiqueta })));
}

function actualizarExportaciones() {
  const formato = filtros.formato.value;
  document.querySelectorAll("[data-exportar]").forEach((a) => {
    const informe = a.dataset.exportar;
    const extra = ["inventario", "productos", "valor-inventario"].includes(informe) ? { categoria_id: parametros().categoria_id } : parametros();
    a.href = `/api/v1/exportaciones/${informe}?${consulta({ ...extra, formato })}`;
    a.setAttribute("download", "");
    a.hidden = (informe === "valor-inventario" && !puede("productos.ver_costos")) || (informe === "movimientos" && !puede("movimientos.ver"));
    if (!puede("informes.exportar")) a.hidden = true;
  });
}

// Cada bloque se carga por su cuenta y en paralelo: uno lento o con error no frena a los
// demás, y cambiar un filtro cancela las consultas anteriores que sigan en vuelo.
const cargarKpis = cargador(document.getElementById("kpis"));
const cargarVendidos = cargador(document.getElementById("vendidos"));
const cargarValor = cargador(document.getElementById("valor"));

function cargar() {
  actualizarExportaciones();
  const p = parametros();
  cargarKpis(async (signal) => {
    const { data: ventas } = await api("GET", `/api/v1/informes/ventas?${consulta(p)}`, { signal });
    const t = ventas.totales;
    return [
      kpi(numero(t.cantidad_ventas), "Ventas confirmadas"),
      kpi(dinero(t.importe_total), "Importe total"),
      kpi(dinero(t.ticket_promedio), "Ticket promedio"),
      ...(t.margen !== undefined ? [kpi(dinero(t.margen), "Margen")] : []),
      kpi(numero(ventas.anuladas.cantidad_ventas), "Anuladas"),
    ];
  });
  cargarVendidos(async (signal) => {
    const { data: vendidos } = await api("GET", `/api/v1/informes/mas-vendidos?${consulta({ ...p, limite: 10 })}`, { signal });
    return tabla(
      [
        { titulo: "#", celda: (r) => r.posicion, numero: true },
        { titulo: "Producto", celda: (r) => r.producto },
        { titulo: "Unidades", celda: (r) => numero(r.unidades), numero: true },
        { titulo: "Importe", celda: (r) => dinero(r.importe), numero: true },
      ],
      vendidos.productos,
      { vacio: "Sin ventas en el período." },
    );
  });
  if (puede("productos.ver_costos")) {
    cargarValor(async (signal) => {
      const { data: valor } = await api("GET", `/api/v1/informes/valor-inventario?${consulta({ categoria_id: p.categoria_id })}`, { signal });
      return tabla(
        [
          { titulo: "Categoría", celda: (c) => c.categoria },
          { titulo: "Unidades", celda: (c) => numero(c.unidades), numero: true },
          { titulo: "A costo", celda: (c) => dinero(c.valor_costo), numero: true },
          { titulo: "A venta", celda: (c) => dinero(c.valor_venta), numero: true },
        ],
        [...valor.categorias, { categoria: "Total", ...valor.totales }],
        { vacio: "Sin stock." },
      );
    });
  }
}

async function cargarCategorias() {
  for (const c of await categorias()) filtros.categoria_id.append(h("option", { value: c.id, text: c.nombre }));
}

// El formato de exportación solo cambia los enlaces: no hace falta volver a consultar.
filtros.addEventListener("change", (e) => (e.target.name === "formato" ? actualizarExportaciones() : cargar()));
filtros.addEventListener("submit", (e) => e.preventDefault());
cargarCategorias().catch(() => {});
cargar();
