import { api } from "../core/api.js";
import { cargador } from "../core/carga.js";
import { consulta, fechaHora, paginacion, tabla } from "../core/formato.js";
import { esperar } from "../core/ui.js";

const filtros = document.getElementById("filtros");
let pagina = 1;

function resumen(datos) {
  if (!datos) return "—";
  const texto = Object.entries(datos)
    .filter(([, v]) => v !== null && typeof v !== "object")
    .slice(0, 4)
    .map(([k, v]) => `${k}: ${v}`)
    .join(" · ");
  return texto || "—";
}

const cargarLista = cargador(document.getElementById("lista"), { filtros });
function cargar() {
  const parametros = consulta({ ...Object.fromEntries(new FormData(filtros)), pagina, por_pagina: 25 });
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/auditoria?${parametros}`, { signal });
    return [tabla(
      [
        { titulo: "Fecha", celda: (a) => fechaHora(a.fecha) },
        { titulo: "Usuario", celda: (a) => a.usuario?.nombre || "Sistema" },
        { titulo: "Acción", celda: (a) => a.accion },
        { titulo: "Detalle", celda: (a) => resumen(a.datos_despues || a.datos_antes) },
      ],
      r.data,
      { vacio: "Sin registros en ese período." },
    ), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
filtros.addEventListener("input", filtrar);
filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
cargar();
