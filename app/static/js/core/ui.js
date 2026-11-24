// Utilidades de interfaz: avisos (toasts), errores por campo y estado de botones.

export function aviso(mensaje, tipo = "exito", duracionMs = 4000) {
  const contenedor = document.getElementById("toasts");
  if (!contenedor) return;
  const el = document.createElement("div");
  el.className = `toast toast-${tipo}`;
  el.setAttribute("role", tipo === "error" ? "alert" : "status");
  el.textContent = mensaje; // textContent: nunca se interpreta como HTML
  contenedor.append(el);
  setTimeout(() => el.remove(), duracionMs);
}

export function mostrarErrorCampo(input, mensaje) {
  const error = document.getElementById(`${input.id}-error`);
  input.setAttribute("aria-invalid", mensaje ? "true" : "false");
  if (mensaje) input.setAttribute("aria-describedby", `${input.id}-error`);
  else input.removeAttribute("aria-describedby");
  if (error) {
    error.textContent = mensaje || "";
    error.hidden = !mensaje;
  }
}

export function ocupado(boton, estado, texto = "Procesando…") {
  const etiqueta = boton.querySelector(".boton-texto") || boton;
  if (estado) {
    boton.dataset.textoOriginal = etiqueta.textContent;
    etiqueta.textContent = texto;
  } else if (boton.dataset.textoOriginal) {
    etiqueta.textContent = boton.dataset.textoOriginal;
  }
  boton.disabled = estado;
  boton.setAttribute("aria-busy", String(estado));
}
