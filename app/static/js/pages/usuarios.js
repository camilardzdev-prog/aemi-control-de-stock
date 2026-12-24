// Usuarios: alta, edición de nombre/rol, activación y restablecimiento de contraseña.
// Las reglas (último administrador, no quitarse el propio rol, cierre de sesiones) las
// aplica el servidor; acá se muestran sus mensajes.
import { api, nuevaClave } from "../core/api.js";
import { cargador } from "../core/carga.js";
import { abrirFormulario } from "../core/dialogo.js";
import { consulta, fechaHora, h, paginacion, reemplazarFila, tabla } from "../core/formato.js";
import { aviso, esperar } from "../core/ui.js";

const ROLES = [
  ["admin", "Administrador", "Todo, incluidos costos, usuarios y configuración."],
  ["empleado", "Empleado", "Vende, consulta productos y ventas, registra entradas de mercadería."],
  ["caja", "Caja", "Vende, consulta ventas, clientes y saldos, y registra cobros de cuenta corriente."],
  ["deposito", "Depósito", "Compras, ajustes, conteos y movimientos de stock. Sin costos históricos ni márgenes."],
  ["auditor", "Auditor", "Solo lectura: ventas, movimientos, informes y auditoría. Nunca ve costos ni márgenes."],
];
const etiqueta = Object.fromEntries(ROLES.map(([r, e]) => [r, e]));
const AYUDA_PASSWORD = "Mínimo 12 caracteres, sin el nombre ni el email. Conviene una frase de varias palabras.";

const filtros = document.getElementById("filtros");
const lista = document.getElementById("lista");
const cargarLista = cargador(lista, { filtros });
const clave = (u) => u.id;
let pagina = 1;

const columnas = [
  { titulo: "Nombre", celda: (u) => u.nombre },
  { titulo: "Email", celda: (u) => u.email },
  { titulo: "Rol", celda: (u) => etiqueta[u.rol] || u.rol },
  { titulo: "Estado", celda: (u) => (u.activo ? "Activo" : "Desactivado") },
  { titulo: "Último ingreso", celda: (u) => fechaHora(u.ultimo_login) },
  { titulo: "Acciones", celda: (u) => h("div", { class: "acciones" },
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Editar", "aria-label": `Editar ${u.nombre}`, onclick: () => editar(u) }),
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Contraseña", "aria-label": `Restablecer la contraseña de ${u.nombre}`, onclick: () => restablecer(u) }),
    h("button", { type: "button", class: "boton boton-secundario boton-chico", text: u.activo ? "Desactivar" : "Activar", "aria-label": `${u.activo ? "Desactivar" : "Activar"} a ${u.nombre}`, onclick: () => cambiarActivo(u) })) },
];

function cargar() {
  const datos = Object.fromEntries(new FormData(filtros));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/usuarios?${consulta({ ...datos, pagina, por_pagina: 25 })}`, { signal });
    return [tabla(columnas, r.data, { vacio: "No hay usuarios con esos filtros.", clave }), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

const opcionesRol = ROLES.map(([valor, texto]) => [valor, texto]);

function nuevo() {
  abrirFormulario({
    titulo: "Nuevo usuario",
    campos: [
      { nombre: "nombre", etiqueta: "Nombre", requerido: true, atributos: { maxlength: 120, autocomplete: "off" } },
      { nombre: "email", etiqueta: "Email", tipo: "email", requerido: true, atributos: { maxlength: 190, autocomplete: "off" } },
      { nombre: "rol", etiqueta: "Rol", tipo: "select", opciones: opcionesRol, valor: "empleado" },
      { nombre: "password", etiqueta: "Contraseña inicial", tipo: "password", requerido: true, ayuda: `${AYUDA_PASSWORD} La persona puede cambiarla en "Mi cuenta".`, atributos: { autocomplete: "new-password", maxlength: 256 } },
    ],
    alGuardar: async (datos, claveIdem) => {
      await api("POST", "/api/v1/usuarios", { cuerpo: datos, clave: claveIdem });
      aviso(`Usuario ${datos.email} creado.`);
      cargar();
    },
  });
}

function editar(u) {
  abrirFormulario({
    titulo: `Editar ${u.nombre}`,
    intro: "Si cambiás el rol, la persona tiene que volver a ingresar.",
    campos: [
      { nombre: "nombre", etiqueta: "Nombre", requerido: true, valor: u.nombre, atributos: { maxlength: 120 } },
      { nombre: "rol", etiqueta: "Rol", tipo: "select", opciones: opcionesRol, valor: u.rol },
    ],
    alGuardar: async (datos, claveIdem) => {
      const cambios = Object.fromEntries(Object.entries(datos).filter(([k, v]) => v !== u[k]));
      if (!Object.keys(cambios).length) return;
      const { data } = await api("PATCH", `/api/v1/usuarios/${u.id}`, { cuerpo: cambios, clave: claveIdem });
      reemplazarFila(lista, columnas, data, clave) || cargar();
      aviso(cambios.rol ? "Rol actualizado: se cerraron sus sesiones." : "Usuario actualizado.");
    },
  });
}

function restablecer(u) {
  abrirFormulario({
    titulo: `Restablecer contraseña de ${u.nombre}`,
    intro: "Se cierran todas sus sesiones y se desbloquea la cuenta si estaba bloqueada por intentos fallidos.",
    campos: [{ nombre: "password", etiqueta: "Contraseña nueva", tipo: "password", requerido: true, ayuda: AYUDA_PASSWORD, atributos: { autocomplete: "new-password", maxlength: 256 } }],
    textoBoton: "Restablecer",
    alGuardar: async (datos, claveIdem) => {
      await api("POST", `/api/v1/usuarios/${u.id}/password`, { cuerpo: datos, clave: claveIdem });
      aviso("Contraseña restablecida. Comunicásela a la persona por un medio seguro.");
    },
  });
}

async function cambiarActivo(u) {
  if (!confirm(`¿${u.activo ? "Desactivar" : "Activar"} a ${u.nombre}?${u.activo ? " Se cierran sus sesiones." : ""}`)) return;
  try {
    const { data } = await api("PATCH", `/api/v1/usuarios/${u.id}`, { cuerpo: { activo: !u.activo }, clave: nuevaClave() });
    aviso(`Usuario ${data.activo ? "activado" : "desactivado"}.`);
    cargar();
  } catch (error) {
    aviso(error.message, "error"); // por ejemplo: "Debe quedar al menos un administrador activo."
  }
}

const filtroRol = document.getElementById("f-rol");
for (const [valor, texto] of ROLES) filtroRol.append(h("option", { value: valor, text: texto }));
document.getElementById("roles").replaceChildren(...ROLES.map(([, texto, descripcion]) => h("li", {}, h("strong", { text: texto }), h("span", { class: "ayuda", text: descripcion }))));
const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
filtros.addEventListener("input", filtrar);
filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
document.getElementById("nuevo").addEventListener("click", nuevo);
cargar();
