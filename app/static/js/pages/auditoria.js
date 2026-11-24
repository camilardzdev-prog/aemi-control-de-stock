import { api } from "../core/api.js";
import { consulta, fechaHora, h, paginacion, tabla } from "../core/formato.js";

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

async function cargar() {
  const lista = document.getElementById("lista");
  try {
    const r = await api("GET", `/api/v1/auditoria?${consulta({ ...Object.fromEntries(new FormData(filtros)), pagina, por_pagina: 25 })}`);
    lista.replaceChildren(tabla(
      [
        { titulo: "Fecha", celda: (a) => fechaHora(a.fecha) },
        { titulo: "Usuario", celda: (a) => a.usuario?.nombre || "Sistema" },
        { titulo: "Acción", celda: (a) => a.accion },
        { titulo: "Detalle", celda: (a) => resumen(a.datos_despues || a.datos_antes) },
      ],
      r.data,
      { vacio: "Sin registros en ese período." },
    ), paginacion(r.meta, (n) => { pagina = n; cargar(); }));
  } catch (error) {
    lista.replaceChildren(h("p", { class: "campo-error", text: error.message }));
  }
}

filtros.addEventListener("change", () => { pagina = 1; cargar(); });
cargar();
