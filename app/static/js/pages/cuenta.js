// Mi cuenta: cambio de la propia contraseña (cualquier rol).
import { api } from "../core/api.js";
import { mostrarErrores } from "../core/formato.js";
import { aviso, ocupado } from "../core/ui.js";

const form = document.getElementById("form-password");
const errorGeneral = document.getElementById("error-password");

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  errorGeneral.hidden = true;
  if (form.nueva.value !== form.repetir.value) {
    mostrarErrores(form, { campos: { repetir: ["No coincide con la contraseña nueva."] } });
    form.repetir.focus();
    return;
  }
  const boton = form.querySelector("[type=submit]");
  ocupado(boton, true, "Guardando…");
  try {
    // El servidor rota el token CSRF y la sesión de este dispositivo (api() lo actualiza).
    await api("POST", "/api/v1/auth/cambiar-password", { cuerpo: { actual: form.actual.value, nueva: form.nueva.value } });
    mostrarErrores(form, null);
    form.reset();
    aviso("Contraseña actualizada. Se cerraron tus sesiones en otros dispositivos.");
  } catch (error) {
    mostrarErrores(form, error);
    errorGeneral.textContent = error.message;
    errorGeneral.hidden = false;
  } finally {
    ocupado(boton, false);
  }
});
