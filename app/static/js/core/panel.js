// Comportamiento común del panel: menú en celular (con teclado y Escape) y cierre de sesión.
import { api } from "./api.js";
import { olvidarCache } from "./cache.js";
import { aviso } from "./ui.js";

const panel = document.getElementById("panel");
const boton = document.getElementById("abrir-menu");
const velo = document.getElementById("velo");
const lateral = document.getElementById("lateral");

function abrir(estado) {
  panel.classList.toggle("menu-abierto", estado);
  boton.setAttribute("aria-expanded", String(estado));
  velo.hidden = !estado;
  if (estado) lateral.querySelector("a")?.focus();
  else boton.focus({ preventScroll: true });
}

boton?.addEventListener("click", () => abrir(!panel.classList.contains("menu-abierto")));
velo?.addEventListener("click", () => abrir(false));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && panel.classList.contains("menu-abierto")) abrir(false);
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
