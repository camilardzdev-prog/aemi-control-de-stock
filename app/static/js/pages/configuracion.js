import { api, nuevaClave, subir } from "../core/api.js";
import { cargarFormularios, compartir } from "../core/carga.js";
import { aCentavos, aTexto } from "../core/decimal.js";
import { h, mostrarErrores } from "../core/formato.js";
import { aviso, ocupado } from "../core/ui.js";

const formAvisos = document.getElementById("form-avisos");
const formPrueba = document.getElementById("form-prueba");
const formResumen = document.getElementById("form-resumen");
const vistaResumen = document.getElementById("resumen-vista");
const formRetencion = document.getElementById("form-retencion");
const previa = document.getElementById("previa");

const MODOS = {
  desactivado: "Desactivado: no se envía ningún correo.",
  archivo: "Modo prueba: los correos se guardan en instance/correos y no salen del equipo.",
  smtp: "Envío real por SMTP.",
};

// ------------------------------------------------------------------ negocio y moneda
const formNegocio = document.getElementById("form-negocio");
const formMoneda = document.getElementById("form-moneda");

async function completarNegocio() {
  const { data } = await api("GET", "/api/v1/configuracion/negocio");
  formNegocio.nombre.value = data.negocio.nombre || "";
  formNegocio.cuit.value = data.negocio.cuit || "";
  formMoneda.codigo.value = data.moneda.codigo || "";
  formMoneda.simbolo.value = data.moneda.simbolo || "";
  mostrarLogo(data.negocio.logo_url);
}

// ------------------------------------------------------------------ logo
const formLogo = document.getElementById("form-logo");
const vistaLogo = document.getElementById("logo-vista");
const quitarLogo = document.getElementById("logo-quitar");
const guardarLogo = formLogo.querySelector("[type=submit]");
let logoGuardado = null;

/** Muestra el logo guardado o, si se eligió un archivo, cómo quedaría. */
function mostrarLogo(guardado) {
  logoGuardado = guardado;
  if (vistaLogo.src.startsWith("blob:")) URL.revokeObjectURL(vistaLogo.src);
  const [elegido] = formLogo.imagen.files;
  const url = elegido ? URL.createObjectURL(elegido) : guardado;
  if (url) vistaLogo.src = url;
  else vistaLogo.removeAttribute("src");
  vistaLogo.hidden = !url;
  quitarLogo.hidden = !guardado;
  guardarLogo.disabled = !elegido;
}

vistaLogo.addEventListener("error", () => { vistaLogo.hidden = true; }); // el archivo elegido no es una imagen
formLogo.imagen.addEventListener("change", () => { mostrarErrores(formLogo, null); mostrarLogo(logoGuardado); });

async function cambiarLogo(boton, texto, pedir, mensaje) {
  ocupado(boton, true, texto);
  try {
    const { data } = await pedir();
    ocupado(boton, false);
    formLogo.reset();
    mostrarErrores(formLogo, null);
    mostrarLogo(data.logo_url);
    aviso(mensaje);
  } catch (error) {
    ocupado(boton, false);
    mostrarErrores(formLogo, error);
    if (!error.campos?.imagen) aviso(error.message, "error");
  }
}

formLogo.addEventListener("submit", (e) => {
  e.preventDefault();
  if (guardarLogo.disabled) return;
  const datos = new FormData(formLogo);
  cambiarLogo(guardarLogo, "Guardando…", () => subir("/api/v1/configuracion/negocio/logo", datos), "Logo guardado. Lo vas a ver en el menú al cambiar de pantalla.");
});
quitarLogo.addEventListener("click", () => {
  if (!confirm("¿Quitar el logo del negocio? El archivo se borra.")) return;
  cambiarLogo(quitarLogo, "Quitando…", () => api("DELETE", "/api/v1/configuracion/negocio/logo"), "Logo quitado.");
});

function guardarCon(formulario, ruta, armar, mensaje, alGuardar = () => {}) {
  formulario.addEventListener("submit", async (e) => {
    e.preventDefault();
    const boton = formulario.querySelector("[type=submit]");
    ocupado(boton, true, "Guardando…");
    try {
      const { data } = await api("PUT", ruta, { cuerpo: armar(), clave: nuevaClave() });
      mostrarErrores(formulario, null);
      alGuardar(data);
      aviso(mensaje);
    } catch (error) {
      mostrarErrores(formulario, error);
      aviso(error.message, "error");
    } finally {
      ocupado(boton, false);
    }
  });
}
guardarCon(formNegocio, "/api/v1/configuracion/negocio",
  () => ({ nombre: formNegocio.nombre.value.trim(), cuit: formNegocio.cuit.value.trim() || null }), "Datos del negocio guardados.");
guardarCon(formMoneda, "/api/v1/configuracion/moneda",
  () => ({ codigo: formMoneda.codigo.value.trim().toUpperCase(), simbolo: formMoneda.simbolo.value.trim() }),
  "Moneda guardada. Recargá la página para ver los importes con el formato nuevo.");

/** "12,5" -> "12.50"; vacío = sin definir; lo inválido se envía igual y lo rechaza el servidor. */
function porcentaje(texto) {
  if (!texto) return null;
  const centesimos = aCentavos(texto);
  return centesimos === null ? texto : aTexto(centesimos);
}

const formPoliticas = document.getElementById("form-politicas");
guardarCon(formPoliticas, "/api/v1/configuracion/politicas",
  () => ({
    descuento_maximo_porcentaje: porcentaje(formPoliticas.descuento_maximo_porcentaje.value.trim()),
    liberar_reservas_vencidas: formPoliticas.liberar_reservas_vencidas.checked,
  }), "Políticas guardadas.", mostrarPoliticas);

async function completarPoliticas() {
  const { data } = await api("GET", "/api/v1/configuracion/politicas");
  mostrarPoliticas(data);
}

function mostrarPoliticas(data) {
  const tope = data.descuento_maximo_porcentaje;
  document.getElementById("po-estado").textContent = tope === null
    ? "Hoy solo el administrador puede aplicar descuentos, porque no hay un máximo definido. Escribilo para habilitar a los empleados."
    : Number(tope) === 0 ? "Solo el administrador puede aplicar descuentos: el máximo de los empleados es 0 %."
      : `Los empleados pueden descontar hasta ${String(Number(tope)).replace(".", ",")} % de cada venta. El administrador no tiene límite.`;
  formPoliticas.descuento_maximo_porcentaje.value = (data.descuento_maximo_porcentaje ?? "").replace(".", ",");
  formPoliticas.liberar_reservas_vencidas.checked = data.liberar_reservas_vencidas;
}

function mostrarCorreo(c) {
  document.getElementById("estado-correo").replaceChildren(h("ul", { class: "lista" },
    h("li", {}, h("span", { text: "Modo" }), h("strong", { text: MODOS[c.modo] || c.modo })),
    h("li", {}, h("span", { text: "Servidor" }), h("span", { text: c.servidor ? `${c.servidor}:${c.puerto} (${c.seguridad})` : "Sin configurar" })),
    h("li", {}, h("span", { text: "Remitente" }), h("span", { text: c.remitente || "Sin configurar" })),
    c.proveedor === "gmail" ? h("li", {}, h("span", { text: "Proveedor" }), h("span", { text: "Gmail / Google Workspace (contraseña de aplicación)" })) : null,
    c.modo === "smtp" && !c.envio_real_permitido ? h("li", {}, h("span", { text: "Envío real" }), h("strong", { text: "Bloqueado en esta copia (no es producción)" })) : null,
  ));
  const advertencias = document.getElementById("advertencias-correo");
  advertencias.replaceChildren(...(c.advertencias || []).map((t) => h("li", { text: t })));
  advertencias.hidden = !c.advertencias?.length;
  modoCorreo = c.modo;
}

function completarAvisos(avisos) {
  formAvisos.activo.checked = avisos.activo;
  formAvisos.destinatarios_stock.value = avisos.destinatarios_stock.join("\n");
  formAvisos.responder_a.value = avisos.responder_a || "";
}

async function completarRetencion() {
  const { data } = await api("GET", "/api/v1/configuracion/retencion");
  for (const k of ["idempotencia_dias", "correos_archivo_dias", "logs_dias"]) formRetencion[k].value = data[k];
}

// Cada tarjeta carga por su cuenta: si una falla, las demás se pueden usar igual.
function cargar() {
  const correo = compartir(() => api("GET", "/api/v1/configuracion/correo").then((r) => r.data));
  cargarFormularios([formNegocio, formMoneda, formLogo], completarNegocio);
  cargarFormularios([formPrueba], async () => mostrarCorreo((await correo()).correo));
  cargarFormularios([formResumen], completarResumen);
  cargarFormularios([formAvisos], async () => completarAvisos((await correo()).avisos));
  cargarFormularios([formPoliticas], completarPoliticas);
  cargarFormularios([formRetencion], completarRetencion);
}

// ------------------------------------------------------------------ resultado de un envío
function describirEnvio(e) {
  if (e.estado === "fallido") return "no se envió: podés reintentar.";
  if (e.estado === "incierto") return "sin confirmación: puede haber llegado, verificalo antes de reenviar.";
  if (e.estado === "archivado") return "guardado en instance/correos, sin enviar.";
  if (!e.rechazados.length) return `Enviado a ${e.destinatarios} destinatario(s).`;
  return `Enviado a ${e.aceptados} de ${e.destinatarios}. El servidor rechazó: ${e.rechazados.map((r) => r.email).join(", ")}.`;
}

function describirResumen(data) {
  const partes = data.envios.map((e) => `${e.audiencia === "con_costos" ? "Con costos" : "Sin costos"}: ${describirEnvio(e)}`);
  if (data.omitidos_sin_confirmar.length) partes.push(`Sin confirmar de un envío anterior, no se reenvió: ${data.omitidos_sin_confirmar.join(", ")}.`);
  return partes.join(" ");
}

// ------------------------------------------------------------------ correo de prueba
let modoCorreo = null;
const MENSAJES_PRUEBA = {
  archivo: (d) => `Modo prueba: el correo se guardó en instance/correos/${d.archivo} y no salió del equipo.`,
  desactivado: () => "El correo está desactivado (MAIL_MODO=desactivado): no se envió nada.",
};

formPrueba.addEventListener("submit", async (e) => {
  e.preventDefault();
  const resultado = document.getElementById("resultado-prueba");
  resultado.hidden = true;
  const para = formPrueba.para.value.trim();
  if (modoCorreo === "smtp" && !confirm(`Se enviará un correo REAL a ${para}. ¿Continuar?`)) return;
  const boton = formPrueba.querySelector("[type=submit]");
  ocupado(boton, true, "Enviando…");
  try {
    const { data } = await enviarCorreo("/api/v1/configuracion/correo/prueba", { para });
    mostrarErrores(formPrueba, null);
    resultado.className = "ayuda";
    resultado.textContent = data.rechazados?.length ? describirEnvio(data) : data.enviado ? `Correo de prueba enviado a ${para}. Revisá la bandeja de entrada y la carpeta de spam.` : (MENSAJES_PRUEBA[data.modo]?.(data) || "No se envió.");
  } catch (error) {
    mostrarErrores(formPrueba, error);
    // Mensajes claros del servidor: contraseña de aplicación, límite diario, conexión…
    resultado.className = "campo-error";
    resultado.textContent = error.message;
  } finally {
    resultado.hidden = false;
    ocupado(boton, false);
  }
});

// ------------------------------------------------------------------ resumen diario
async function completarResumen() {
  const { data } = await api("GET", "/api/v1/configuracion/resumen-diario");
  formResumen.activo.checked = data.activo;
  formResumen.destinatarios.value = data.destinatarios.join("\n");
  const { con_costos: con, sin_costos: sin } = data.audiencias;
  document.getElementById("r-audiencias").textContent = data.destinatarios.length
    ? `Con costos: ${con.length ? con.join(", ") : "nadie"} · Sin costos: ${sin.length ? sin.join(", ") : "nadie"}`
    : "";
}

formResumen.addEventListener("submit", async (e) => {
  e.preventDefault();
  const boton = formResumen.querySelector("[type=submit]");
  ocupado(boton, true, "Guardando…");
  try {
    await api("PUT", "/api/v1/configuracion/resumen-diario", {
      clave: nuevaClave(),
      cuerpo: { activo: formResumen.activo.checked, destinatarios: formResumen.destinatarios.value.split(/\s*[\n,;]\s*/).filter(Boolean) },
    });
    mostrarErrores(formResumen, null);
    aviso("Resumen diario guardado.");
    await completarResumen();
  } catch (error) {
    mostrarErrores(formResumen, error);
    aviso(error.message, "error");
  } finally {
    ocupado(boton, false);
  }
});

document.getElementById("resumen-previa").addEventListener("click", async () => {
  try {
    const { data } = await api("GET", "/api/v1/resumen-diario/vista-previa");
    vistaResumen.textContent = data.mensajes.length
      ? data.mensajes.map((m) => `${m.incluye_costos ? "CON COSTOS" : "SIN COSTOS"} · Para: ${m.destinatarios.join(", ")}\nAsunto: ${m.asunto}\n\n${m.texto}`).join("\n\n────────────\n\n")
      : "No hay destinatarios activos guardados: no se enviaría nada.";
    vistaResumen.hidden = false;
  } catch (error) {
    aviso(error.message, "error");
  }
});

document.getElementById("resumen-enviar").addEventListener("click", async (e) => {
  if (!confirm("¿Enviar ahora el resumen de ventas de ayer a los destinatarios guardados?")) return;
  const boton = e.currentTarget;
  ocupado(boton, true, "Enviando…");
  try {
    let { data } = await enviarCorreo("/api/v1/resumen-diario/enviar", { forzar: false });
    // Sin forzar llega solo a quienes falta. Reenviarlo a todos se decide con el motivo a la vista.
    if (data.puede_forzar) {
      if (!confirm(`${data.motivo} ¿Enviarlo de nuevo a TODOS los destinatarios?`)) return;
      ({ data } = await enviarCorreo("/api/v1/resumen-diario/enviar", { forzar: true }));
    }
    const conProblemas = (data.envios || []).some((e) => e.error || e.rechazados.length) || data.omitidos_sin_confirmar?.length;
    aviso(data.motivo || describirResumen(data), conProblemas ? "error" : undefined, 12000);
  } catch (error) {
    aviso(error.message, "error");
  } finally {
    ocupado(boton, false);
  }
});

formAvisos.addEventListener("submit", async (e) => {
  e.preventDefault();
  const boton = formAvisos.querySelector("[type=submit]");
  ocupado(boton, true, "Guardando…");
  try {
    await api("PUT", "/api/v1/configuracion/avisos", {
      clave: nuevaClave(),
      cuerpo: {
        activo: formAvisos.activo.checked,
        destinatarios_stock: formAvisos.destinatarios_stock.value.split(/\s*[\n,;]\s*/).filter(Boolean),
        responder_a: formAvisos.responder_a.value.trim() || null,
      },
    });
    mostrarErrores(formAvisos, null);
    aviso("Avisos guardados.");
  } catch (error) {
    mostrarErrores(formAvisos, error);
    aviso(error.message, "error");
  } finally {
    ocupado(boton, false);
  }
});

document.getElementById("vista-previa").addEventListener("click", async () => {
  try {
    const { data } = await api("GET", "/api/v1/avisos/stock/vista-previa");
    previa.textContent = data.hay_aviso
      ? `Para: ${data.destinatarios.join(", ") || "(sin destinatarios)"}\nAsunto: ${data.asunto}\n\n${data.texto}`
      : "No hay productos agotados ni con stock bajo: hoy no se enviaría ningún aviso.";
    previa.hidden = false;
  } catch (error) {
    aviso(error.message, "error");
  }
});

document.getElementById("enviar-ahora").addEventListener("click", async (e) => {
  if (!confirm("¿Enviar ahora el aviso de stock a los destinatarios guardados?")) return;
  const boton = e.currentTarget;
  ocupado(boton, true, "Enviando…");
  try {
    const { data } = await enviarCorreo("/api/v1/avisos/stock/enviar", {});
    aviso(data.motivo || (data.enviado ? describirEnvio(data) : `Aviso generado sin enviar (modo ${data.modo}).`), data.rechazados?.length ? "error" : undefined, data.rechazados?.length ? 12000 : undefined);
  } catch (error) {
    aviso(error.message, "error");
  } finally {
    ocupado(boton, false);
  }
});

formRetencion.addEventListener("submit", async (e) => {
  e.preventDefault();
  const cuerpo = Object.fromEntries(["idempotencia_dias", "correos_archivo_dias", "logs_dias"].map((k) => [k, Number(formRetencion[k].value)]));
  try {
    await api("PUT", "/api/v1/configuracion/retencion", { cuerpo, clave: nuevaClave() });
    mostrarErrores(formRetencion, null);
    aviso("Retención guardada.");
  } catch (error) {
    mostrarErrores(formRetencion, error);
    aviso(error.message, "error");
  }
});

document.getElementById("simular").addEventListener("click", async () => {
  try {
    const { data } = await api("POST", "/api/v1/configuracion/retencion/depurar?simular=1", { cuerpo: {} });
    aviso(`Se depurarían ${data.claves_idempotencia} clave(s), ${data.correos_archivo} correo(s) y ${data.logs_rotados} log(s).`);
  } catch (error) {
    aviso(error.message, "error");
  }
});

cargar();


// Un reintento tras un corte de red consulta la misma intención.
const intentosCorreo = new Map();
async function enviarCorreo(ruta, cuerpo) {
  const id = JSON.stringify([ruta, cuerpo]);
  const clave = intentosCorreo.get(id) || nuevaClave();
  intentosCorreo.set(id, clave);
  try {
    const respuesta = await api("POST", ruta, { cuerpo, clave });
    if (!respuesta?.data) throw new Error("Respuesta incompleta. Verificá el envío.");
    intentosCorreo.delete(id);
    return respuesta;
  } catch (error) {
    if (error.code === "correo_pendiente") {
      if (confirm(error.message + " ¿Ya verificaste y querés habilitar un nuevo intento manual?")) {
        intentosCorreo.delete(id);
      }
    } else if (error.status > 0 && error.status < 500 || error.code === "credenciales_invalidas") {
      intentosCorreo.delete(id);
    }
    throw error;
  }
}
