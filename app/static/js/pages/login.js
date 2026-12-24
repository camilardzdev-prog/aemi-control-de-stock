import { api, ErrorApi } from "../core/api.js";
import { hayBorradores } from "../core/borrador.js";
import { olvidarCache } from "../core/cache.js";
import { mostrarErrorCampo, ocupado } from "../core/ui.js";

const form = document.getElementById("form-login");
const email = document.getElementById("email");
const password = document.getElementById("password");
const errorGeneral = document.getElementById("login-error");
const boton = document.getElementById("boton-ingresar");
const verPassword = document.getElementById("ver-password");

document.getElementById("login-borrador").hidden = !hayBorradores();

/** Solo destinos de este mismo sitio (el navegador decide a dónde lleva realmente el texto). */
function destinoSeguro(valor) {
  const destino = new URL(valor || "/", location.origin);
  return destino.origin === location.origin ? destino.href : "/";
}

function validar() {
  let ok = true;
  const valorEmail = email.value.trim();
  if (!valorEmail || !/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(valorEmail)) {
    mostrarErrorCampo(email, "Ingresá un email válido.");
    ok = false;
  } else {
    mostrarErrorCampo(email, "");
  }
  if (!password.value) {
    mostrarErrorCampo(password, "Ingresá tu contraseña.");
    ok = false;
  } else {
    mostrarErrorCampo(password, "");
  }
  return ok;
}

function mostrarError(mensaje) {
  errorGeneral.textContent = mensaje;
  errorGeneral.hidden = !mensaje;
}

verPassword.addEventListener("click", () => {
  const visible = password.type === "text";
  password.type = visible ? "password" : "text";
  verPassword.setAttribute("aria-pressed", String(!visible));
  verPassword.setAttribute("aria-label", visible ? "Mostrar contraseña" : "Ocultar contraseña");
});

form.addEventListener("submit", async (evento) => {
  evento.preventDefault();
  mostrarError("");
  if (!validar()) return;

  ocupado(boton, true, "Ingresando…");
  try {
    await api(
      "POST",
      "/api/v1/auth/login",
      { cuerpo: { email: email.value.trim(), password: password.value }, redirigirSiNoAutenticado: false },
    );
    olvidarCache(); // nada de la sesión anterior en esta pestaña
    location.assign(destinoSeguro(form.dataset.siguiente));
  } catch (error) {
    password.value = "";
    if (error instanceof ErrorApi && error.code === "csrf_invalido") {
      mostrarError("La página estuvo abierta demasiado tiempo. Recargala e intentá de nuevo.");
    } else {
      mostrarError(error.message);
    }
    password.focus();
  } finally {
    ocupado(boton, false);
  }
});
