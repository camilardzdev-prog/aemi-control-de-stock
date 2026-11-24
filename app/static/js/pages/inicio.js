import { api } from "../core/api.js";
import { aviso, ocupado } from "../core/ui.js";

const boton = document.getElementById("boton-salir");

boton.addEventListener("click", async () => {
  ocupado(boton, true, "Cerrando sesión…");
  try {
    await api("POST", "/api/v1/auth/logout");
  } catch (error) {
    if (error.status !== 401) {
      aviso(error.message, "error");
      ocupado(boton, false);
      return;
    }
  }
  location.assign("/login");
});
