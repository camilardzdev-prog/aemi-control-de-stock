import { api, nuevaClave } from "../core/api.js";
import { h, mostrarErrores } from "../core/formato.js";
import { aviso, ocupado } from "../core/ui.js";

const formAvisos = document.getElementById("form-avisos");
const formRetencion = document.getElementById("form-retencion");
const previa = document.getElementById("previa");

const MODOS = {
  desactivado: "Desactivado: no se envía ningún correo.",
  archivo: "Modo prueba: los correos se guardan en instance/correos y no salen del equipo.",
  smtp: "Envío real por SMTP.",
};

async function cargar() {
  const { data } = await api("GET", "/api/v1/configuracion/correo");
  const c = data.correo;
  document.getElementById("estado-correo").replaceChildren(h("ul", { class: "lista" },
    h("li", {}, h("span", { text: "Modo" }), h("strong", { text: MODOS[c.modo] || c.modo })),
    h("li", {}, h("span", { text: "Servidor" }), h("span", { text: c.servidor ? `${c.servidor}:${c.puerto} (${c.seguridad})` : "[a completar en instance/.env]" })),
    h("li", {}, h("span", { text: "Remitente" }), h("span", { text: c.remitente || "[a completar en instance/.env]" })),
  ));
  formAvisos.activo.checked = data.avisos.activo;
  formAvisos.destinatarios_stock.value = data.avisos.destinatarios_stock.join("\n");
  formAvisos.responder_a.value = data.avisos.responder_a || "";
  const { data: r } = await api("GET", "/api/v1/configuracion/retencion");
  for (const k of ["idempotencia_dias", "correos_archivo_dias", "logs_dias"]) formRetencion[k].value = r[k];
}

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
  ocupado(e.currentTarget, true, "Enviando…");
  try {
    const { data } = await api("POST", "/api/v1/avisos/stock/enviar", { cuerpo: {}, clave: nuevaClave() });
    aviso(data.motivo || (data.enviado ? "Aviso enviado." : `Aviso generado sin enviar (modo ${data.modo}).`));
  } catch (error) {
    aviso(error.message, "error");
  } finally {
    ocupado(e.currentTarget, false);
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

cargar().catch((error) => aviso(error.message, "error"));
