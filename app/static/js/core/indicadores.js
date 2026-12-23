// Tarjetas de indicadores: una principal y las demás en una grilla que siempre queda completa,
// sea cual sea la cantidad que permita ver el rol (reglas .de-N en contenido.css).
import { h } from "./formato.js";
import { icono } from "./iconos.js";

export function indicador(dibujo, valor, etiqueta, extra = null) {
  return h("div", { class: "tarjeta kpi" },
    h("div", { class: "kpi-etiqueta" }, icono(dibujo), h("span", { text: etiqueta })), h("div", { class: "kpi-valor", text: valor }), extra);
}

/** Variación contra el período anterior. pct es el texto del servidor, o null si no hay con qué comparar. */
export function variacion(pct) {
  if (pct === null || pct === undefined) return h("div", { class: "kpi-comparacion", text: "Sin período anterior para comparar" });
  const n = Number(pct);
  const [signo, clase] = n > 0 ? ["▲ +", "sube"] : n < 0 ? ["▼ ", "baja"] : ["= ", ""];
  return h("div", { class: `kpi-comparacion ${clase}`, text: `${signo}${String(pct).replace(".", ",")} % vs. período anterior` });
}

export function tablero(principal, secundarios) {
  principal.classList.add("kpi-principal");
  return [principal, h("div", { class: `kpi-secundarios de-${secundarios.length}` }, secundarios)];
}
