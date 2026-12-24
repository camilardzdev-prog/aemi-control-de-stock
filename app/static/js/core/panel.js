// Comportamiento común del panel: menú en celular (con teclado y Escape), menú contraído en
// escritorio, tema claro u oscuro y cierre de sesión.
import { api } from "./api.js";
import { olvidarAjenos, olvidarBorradores } from "./borrador.js";
import { olvidarCache } from "./cache.js";
import { prepararFiltros } from "./filtros.js";
import { aviso } from "./ui.js";

const panel = document.getElementById("panel");
const lateral = document.getElementById("lateral");
const velo = document.getElementById("velo");
const detras = [document.getElementById("principal"), document.getElementById("barra-celular")];
const abridores = [document.getElementById("abrir-menu"), document.getElementById("mas-opciones")];
let abridor = null;

function abrir(desde) {
  abridor = desde;
  panel.classList.add("menu-abierto");
  velo.hidden = false;
  detras.forEach((el) => { el.inert = true; }); // el foco no sale del menú mientras tapa la pantalla
  abridores.forEach((b) => b.setAttribute("aria-expanded", "true"));
  (lateral.querySelector("[aria-current]") || lateral.querySelector("a")).focus();
}

function cerrar() {
  if (!panel.classList.contains("menu-abierto")) return;
  panel.classList.remove("menu-abierto");
  velo.hidden = true;
  detras.forEach((el) => { el.inert = false; });
  abridores.forEach((b) => b.setAttribute("aria-expanded", "false"));
  abridor?.focus({ preventScroll: true });
}

abridores.forEach((b) => b.addEventListener("click", () => abrir(b)));
document.getElementById("cerrar-menu").addEventListener("click", cerrar);
velo.addEventListener("click", cerrar);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { cerrar(); ocultarGlobo(); } });
// Al pasar a un ancho con menú fijo no puede quedar la página bloqueada detrás.
matchMedia("(min-width: 1025px)").addEventListener("change", (e) => { if (e.matches) cerrar(); });

// Con el teclado del celular abierto, la barra inferior se esconde para no quitarle lugar al campo.
let altoCompleto = window.visualViewport?.height ?? 0;
window.visualViewport?.addEventListener("resize", () => {
  const alto = window.visualViewport.height;
  altoCompleto = Math.max(altoCompleto, alto);
  const escribiendo = document.activeElement?.matches("input, textarea, select");
  panel.classList.toggle("teclado-abierto", Boolean(escribiendo) && alto < altoCompleto * 0.75);
});

// ------------------------------------------------------------------ preferencias del dispositivo
// js/apariencia.js las aplica al abrir cada página; acá se cambian.
const raiz = document.documentElement;

function preferencia(boton, clave, valor, pintar) {
  const activa = () => raiz.dataset[clave] === valor;
  boton.addEventListener("click", () => {
    if (activa()) delete raiz.dataset[clave];
    else raiz.dataset[clave] = valor;
    try {
      if (activa()) localStorage.setItem(`aemicode.${clave}`, valor);
      else localStorage.removeItem(`aemicode.${clave}`);
    } catch {
      // almacenamiento bloqueado: vale solo para esta página
    }
    pintar(activa());
  });
  pintar(activa());
}

const botonTema = document.getElementById("boton-tema");
preferencia(botonTema, "tema", "claro", (claro) => botonTema.setAttribute("aria-pressed", String(claro)));

const botonContraer = document.getElementById("contraer-menu");
preferencia(botonContraer, "menu", "contraido", (contraido) => {
  botonContraer.setAttribute("aria-expanded", String(!contraido));
  botonContraer.title = contraido ? "Expandir menú" : "Contraer menú";
});

// Con el menú contraído, el nombre de cada pantalla aparece al costado del icono.
const globo = document.createElement("div");
globo.className = "globo";
globo.setAttribute("aria-hidden", "true"); // el enlace ya tiene su nombre
globo.hidden = true;
panel.append(globo);
const ocultarGlobo = () => { globo.hidden = true; };
for (const enlace of lateral.querySelectorAll(".menu a")) {
  const mostrar = () => {
    if (raiz.dataset.menu !== "contraido" || !matchMedia("(min-width: 1025px)").matches) return;
    const caja = enlace.getBoundingClientRect();
    globo.textContent = enlace.textContent;
    globo.style.top = `${caja.top + caja.height / 2}px`;
    globo.style.left = `${caja.right + 10}px`;
    globo.hidden = false;
  };
  enlace.addEventListener("pointerenter", mostrar);
  enlace.addEventListener("focus", mostrar);
  enlace.addEventListener("pointerleave", ocultarGlobo);
  enlace.addEventListener("blur", ocultarGlobo);
}
lateral.addEventListener("scroll", ocultarGlobo);

document.getElementById("boton-salir")?.addEventListener("click", async () => {
  try {
    await api("POST", "/api/v1/auth/logout");
  } catch (error) {
    if (error.status !== 401) {
      aviso(error.message, "error");
      return;
    }
  }
  olvidarCache();
  olvidarBorradores();
  location.assign("/login");
});

olvidarAjenos();
document.querySelectorAll("form[data-plegable]").forEach(prepararFiltros);
