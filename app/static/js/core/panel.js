// Comportamiento común del panel: menú en celular (con teclado y Escape) y cierre de sesión.
import { api } from "./api.js";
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
document.addEventListener("keydown", (e) => { if (e.key === "Escape") cerrar(); });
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
  location.assign("/login");
});

document.querySelectorAll("form[data-plegable]").forEach(prepararFiltros);
