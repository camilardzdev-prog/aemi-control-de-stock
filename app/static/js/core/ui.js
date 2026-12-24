// Utilidades de interfaz: avisos (toasts), errores por campo, estado de botones y espera al tipear.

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

/** Un precio de venta en cero puede ser una bonificación o un error: se pregunta antes de guardar. */
export const confirmarSinCargo = (skus) => confirm(
  `Precio de venta $ 0 en ${skus.join(", ")}: se va a entregar sin cobrar. ¿Guardar igual?`);

/**
 * Espera a que el usuario deje de tipear: ejecuta fn una sola vez, `ms` después del último
 * llamado. `.ahora()` la ejecuta ya (Enter) y `.cancelar()` la descarta.
 */
export function esperar(fn, ms = 300) {
  let temporizador;
  const envuelta = (...args) => {
    clearTimeout(temporizador);
    temporizador = setTimeout(() => fn(...args), ms);
  };
  envuelta.ahora = (...args) => {
    clearTimeout(temporizador);
    return fn(...args);
  };
  envuelta.cancelar = () => clearTimeout(temporizador);
  return envuelta;
}
