// Filtros plegables: en el celular un botón "Filtros" los muestra u oculta, para llegar antes a
// la lista, y dice cuántos están en uso. En pantallas anchas están siempre a la vista (formularios.css).
import { h } from "./formato.js";

const botones = new WeakMap(); // formulario -> botón que lo despliega
let contador = 0;

const plegables = (form) => [...form.querySelectorAll(".campo:not(.campo-fijo) :is(input, select)")];

/** Un filtro está en uso si su valor no es el que trae la página. */
function enUso(control) {
  if (control.closest("[data-sin-contar]")) return false;
  if (control.tagName !== "SELECT") return control.value !== control.defaultValue;
  const inicial = [...control.options].findIndex((opcion) => opcion.defaultSelected);
  return control.selectedIndex !== Math.max(0, inicial);
}

function mostrar(form, abierto) {
  form.classList.toggle("filtros-abiertos", abierto);
  botones.get(form)?.setAttribute("aria-expanded", String(abierto));
}

export function prepararFiltros(form) {
  const cantidad = h("span", { class: "filtros-cantidad", hidden: true });
  const boton = h("button", { type: "button", class: "boton boton-secundario filtros-boton", "aria-expanded": "false",
    "aria-controls": plegables(form).map((control) => control.id).join(" "),
    // Con un filtro rechazado no se pliegan: quedaría escondido el motivo.
    onclick: () => mostrar(form, !form.classList.contains("filtros-abiertos") || Boolean(form.querySelector("[data-filtro-error]"))) }, "Filtros", cantidad);
  botones.set(form, boton);
  const buscador = form.querySelector(".campo-fijo");
  if (buscador) buscador.after(boton);
  else form.prepend(boton);

  const contar = () => {
    const activos = plegables(form).filter(enUso).length;
    cantidad.replaceChildren(String(activos), h("span", { class: "sr-solo", text: activos === 1 ? " activo" : " activos" }));
    cantidad.hidden = !activos;
  };
  form.addEventListener("input", contar);
  window.addEventListener("pageshow", contar); // al volver atrás, el navegador repone los valores
}

/** Señala los filtros que rechazó el servidor y los despliega. Sin errores, limpia los anteriores. */
export function marcarErrores(form, campos = {}) {
  for (const control of form.querySelectorAll("[data-filtro-error]")) {
    const id = control.dataset.filtroError;
    document.getElementById(id)?.remove();
    const resto = control.getAttribute("aria-describedby").split(" ").filter((otro) => otro !== id).join(" ");
    if (resto) control.setAttribute("aria-describedby", resto);
    else control.removeAttribute("aria-describedby");
    control.removeAttribute("aria-invalid");
    delete control.dataset.filtroError;
  }
  for (const [nombre, mensaje] of Object.entries(campos)) {
    const control = form.elements[nombre];
    if (!control) continue;
    const id = `filtro-error-${++contador}`;
    control.closest(".campo").append(h("p", { class: "campo-error", id, text: [mensaje].flat().join(" ") }));
    control.setAttribute("aria-invalid", "true");
    control.setAttribute("aria-describedby", [control.getAttribute("aria-describedby"), id].filter(Boolean).join(" "));
    control.dataset.filtroError = id;
    mostrar(form, true);
  }
}
