// Clientes: ABM, ficha con historial (ventas y pedidos) y cuenta corriente (saldo,
// pendientes, movimientos, cobros). Nunca muestra costos ni márgenes.
import { api } from "../core/api.js";
import { cargador } from "../core/carga.js";
import { aCentavos, aTexto, errorImporte } from "../core/decimal.js";
import { abrirDetalle, abrirFormulario, datosDefinicion } from "../core/dialogo.js";
import { consulta, dinero, fechaHora, h, insignia, paginacion, puede, reemplazarFila, tabla } from "../core/formato.js";
import { aviso, esperar } from "../core/ui.js";

const filtros = document.getElementById("filtros");
const lista = document.getElementById("lista");
const cargarLista = cargador(lista, { filtros });
const editar = puede("clientes.editar");
const clave = (c) => c.id;
const CONDICION = { contado: "Contado", cuenta_corriente: "Cuenta corriente" };
const PAGOS = [["efectivo", "Efectivo"], ["transferencia", "Transferencia"], ["debito", "Débito"], ["credito", "Crédito"], ["otro", "Otro"]];
let pagina = 1;

const columnas = [
  { titulo: "Cliente", celda: (c) => h("button", { type: "button", class: "boton-enlace", text: c.nombre, onclick: () => verFicha(c.id) }) },
  { titulo: "CUIT", celda: (c) => c.cuit || "—" },
  { titulo: "Condición", celda: (c) => CONDICION[c.condicion] },
  { titulo: "Lista de precios", celda: (c) => c.lista_precio?.nombre || "Base" },
  { titulo: "Teléfono", celda: (c) => c.telefono || "—" },
  { titulo: "Estado", celda: (c) => (c.activo ? "Activo" : "Desactivado") },
  ...(editar ? [{ titulo: "", celda: (c) => h("button", { type: "button", class: "boton boton-secundario boton-chico", text: "Editar",
    "aria-label": `Editar ${c.nombre}`, onclick: () => formulario(c) }) }] : []),
];

function cargar() {
  const datos = Object.fromEntries(new FormData(filtros));
  return cargarLista(async (signal) => {
    const r = await api("GET", `/api/v1/clientes?${consulta({ ...datos, pagina, por_pagina: 20 })}`, { signal });
    return [tabla(columnas, r.data, { vacio: "No hay clientes con esos filtros.", clave }), paginacion(r.meta, (n) => { pagina = n; cargar(); })];
  });
}

const nulos = (d) => Object.fromEntries(Object.entries(d).map(([k, v]) => [k, v === "" ? null : v]));

async function formulario(cliente = null) {
  let listas = [];
  try {
    ({ data: listas } = await api("GET", "/api/v1/listas-precios?activo=1&por_pagina=100"));
  } catch { /* sin listas: solo precio base o la que ya tiene */ }
  // La lista actual se ofrece siempre, aunque esté desactivada o no se hayan podido cargar las
  // demás: si no, guardar cualquier otro dato se la quitaría sin avisar.
  const listaActual = cliente?.lista_precio ?? null;
  if (listaActual && !listas.some((l) => l.id === listaActual.id)) listas = [...listas, listaActual];
  abrirFormulario({
    titulo: cliente ? `Editar ${cliente.nombre}` : "Nuevo cliente",
    campos: [
      { nombre: "nombre", etiqueta: "Nombre o fantasía", requerido: true, valor: cliente?.nombre, atributos: { maxlength: 160 } },
      { nombre: "razon_social", etiqueta: "Razón social (opcional)", valor: cliente?.razon_social, atributos: { maxlength: 160 } },
      { nombre: "cuit", etiqueta: "CUIT (opcional)", valor: cliente?.cuit, ayuda: "Si lo cargás, se valida el dígito verificador.", atributos: { maxlength: 20, inputmode: "numeric" } },
      { nombre: "telefono", etiqueta: "Teléfono (opcional)", valor: cliente?.telefono, atributos: { maxlength: 40, type: "tel" } },
      { nombre: "email", etiqueta: "Email (opcional)", tipo: "email", valor: cliente?.email, atributos: { maxlength: 190 } },
      { nombre: "direccion", etiqueta: "Dirección (opcional)", valor: cliente?.direccion, atributos: { maxlength: 255 } },
      { nombre: "condicion", etiqueta: "Condición comercial", tipo: "select", valor: cliente?.condicion ?? "contado", opciones: Object.entries(CONDICION) },
      { nombre: "limite_credito", etiqueta: "Límite de crédito (opcional)", valor: cliente?.limite_credito?.replace(".", ","),
        ayuda: "Solo para cuenta corriente. Vacío = sin límite.", atributos: { inputmode: "decimal" } },
      { nombre: "lista_precio_id", etiqueta: "Lista de precios", tipo: "select", valor: cliente?.lista_precio?.id ?? "",
        opciones: [["", "Precio base"], ...listas.map((l) => [String(l.id), l.nombre])] },
      { nombre: "notas", etiqueta: "Notas (opcional)", tipo: "textarea", valor: cliente?.notas, atributos: { maxlength: 2000 } },
      ...(cliente ? [{ nombre: "activo", etiqueta: "Cliente activo", tipo: "checkbox", valor: cliente.activo }] : []),
    ],
    alGuardar: async (datos, claveIdem) => {
      const limite = datos.limite_credito.trim();
      const error = limite ? errorImporte(limite) : null;
      if (error) throw Object.assign(new Error(error), { campos: { limite_credito: [error] } });
      const cuerpo = nulos({ ...datos, lista_precio_id: datos.lista_precio_id ? Number(datos.lista_precio_id) : null,
        limite_credito: limite ? aTexto(aCentavos(limite)) : null });
      if (cliente && cuerpo.lista_precio_id === (listaActual?.id ?? null)) delete cuerpo.lista_precio_id; // sin cambios
      if (cliente) {
        const { data } = await api("PATCH", `/api/v1/clientes/${cliente.id}`, { cuerpo, clave: claveIdem });
        reemplazarFila(lista, columnas, data, clave) || cargar();
        aviso("Cliente actualizado.");
      } else {
        await api("POST", "/api/v1/clientes", { cuerpo, clave: claveIdem });
        aviso("Cliente creado.");
        cargar();
      }
    },
  });
}

// ------------------------------------------------------------------ ficha
async function verFicha(id) {
  let c;
  try {
    ({ data: c } = await api("GET", `/api/v1/clientes/${id}`));
  } catch (error) {
    aviso(error.message, "error");
    return;
  }
  const zonaCuenta = h("div", { "aria-live": "polite" });
  const zonaVentas = h("div", { "aria-live": "polite" });
  const zonaPedidos = h("div", { "aria-live": "polite" });
  const dialogo = abrirDetalle(c.nombre,
    datosDefinicion([
      ["Razón social", c.razon_social], ["CUIT", c.cuit], ["Teléfono", c.telefono], ["Email", c.email], ["Dirección", c.direccion],
      ["Condición", CONDICION[c.condicion]], ["Lista de precios", c.lista_precio?.nombre || "Base"],
      ["Límite de crédito", c.limite_credito ? dinero(c.limite_credito) : "Sin límite"], ["Pedidos abiertos", String(c.pedidos_abiertos)],
      ...(c.saldo !== undefined ? [["Saldo de cuenta corriente", dinero(c.saldo)]] : []), ["Notas", c.notas],
    ]),
    puede("cuentas.ver") ? h("section", { "aria-label": "Cuenta corriente" }, h("h3", { text: "Cuenta corriente" }), zonaCuenta) : null,
    puede("ventas.ver") ? h("section", { "aria-label": "Últimas ventas" }, h("h3", { text: "Últimas ventas" }), zonaVentas) : null,
    puede("pedidos.ver") ? h("section", { "aria-label": "Pedidos" }, h("h3", { text: "Pedidos" }), zonaPedidos) : null);

  if (puede("cuentas.ver")) cargarCuenta(c, zonaCuenta, dialogo);
  if (puede("ventas.ver")) {
    cargador(zonaVentas)(async (signal) => {
      const { data } = await api("GET", `/api/v1/ventas?cliente_id=${c.id}&por_pagina=10`, { signal });
      return tabla([
        { titulo: "Venta", celda: (v) => v.comprobante },
        { titulo: "Fecha", celda: (v) => fechaHora(v.fecha) },
        { titulo: "Pago", celda: (v) => (v.metodo_pago === "cuenta_corriente" ? "Cuenta corriente" : v.metodo_pago) },
        { titulo: "Total", celda: (v) => dinero(v.total), numero: true },
        { titulo: "Estado", celda: (v) => insignia(v.estado) },
      ], data, { vacio: "Todavía no tiene ventas." });
    });
  }
  if (puede("pedidos.ver")) {
    cargador(zonaPedidos)(async (signal) => {
      const { data } = await api("GET", `/api/v1/pedidos?cliente_id=${c.id}&por_pagina=10`, { signal });
      return tabla([
        { titulo: "Pedido", celda: (p) => p.comprobante },
        { titulo: "Fecha", celda: (p) => fechaHora(p.fecha) },
        { titulo: "Estado", celda: (p) => p.estado },
        { titulo: "Subtotal", celda: (p) => dinero(p.subtotal), numero: true },
      ], data, { vacio: "Sin pedidos." });
    });
  }
}

function cargarCuenta(c, zona, dialogo) {
  cargador(zona)(async (signal) => {
    const [{ data: cuenta }, { data: cobros }] = await Promise.all([
      api("GET", `/api/v1/clientes/${c.id}/cuenta`, { signal }),
      api("GET", `/api/v1/cobros?cliente_id=${c.id}&por_pagina=10`, { signal }),
    ]);
    return [
      datosDefinicion([
        ["Saldo", dinero(cuenta.saldo)],
        ["Ventas a cuenta", dinero(cuenta.ventas_a_cuenta)],
        ["Cobrado", dinero(cuenta.cobros)],
        ...(cuenta.credito_disponible !== null ? [["Crédito disponible", dinero(cuenta.credito_disponible)]] : []),
      ]),
      h("h4", { text: "Ventas pendientes de cobro" }),
      tabla([
        { titulo: "Venta", celda: (p) => p.comprobante },
        { titulo: "Fecha", celda: (p) => fechaHora(p.fecha) },
        { titulo: "Total", celda: (p) => dinero(p.total), numero: true },
        { titulo: "Pendiente", celda: (p) => dinero(p.pendiente), numero: true },
      ], cuenta.pendientes, { vacio: "No debe nada." }),
      puede("cobros.registrar") ? h("div", { class: "acciones" }, h("button", { type: "button", class: "boton boton-primario boton-chico",
        text: "Registrar cobro", onclick: () => registrarCobro(c, cuenta, dialogo) })) : null,
      h("h4", { text: "Últimos cobros" }),
      tabla([
        { titulo: "Recibo", celda: (x) => x.comprobante },
        { titulo: "Fecha", celda: (x) => fechaHora(x.fecha) },
        { titulo: "Importe", celda: (x) => dinero(x.importe), numero: true },
        { titulo: "Aplicado a", celda: (x) => x.imputaciones.map((i) => `${i.comprobante} (${dinero(i.importe)})`).join(", ") || "A cuenta" },
        { titulo: "Estado", celda: (x) => (x.estado === "anulado" ? "Anulado" : "Confirmado") },
        ...(puede("cobros.anular") ? [{ titulo: "", celda: (x) => (x.estado === "confirmado" ? h("button", { type: "button",
          class: "boton boton-peligro boton-chico", text: "Anular", "aria-label": `Anular recibo ${x.comprobante}`,
          onclick: () => anularCobro(c, x, dialogo) }) : "") }] : []),
      ], cobros, { vacio: "Sin cobros." }),
    ].filter(Boolean);
  });
}

function registrarCobro(c, cuenta, dialogo) {
  abrirFormulario({
    titulo: `Cobro de ${c.nombre}`,
    intro: `Saldo actual: ${dinero(cuenta.saldo)}. El cobro se aplica a las ventas pendientes más antiguas; lo que sobre queda a favor del cliente.`,
    campos: [
      { nombre: "importe", etiqueta: "Importe", requerido: true, atributos: { inputmode: "decimal" } },
      { nombre: "metodo_pago", etiqueta: "Medio de pago", tipo: "select", opciones: PAGOS, valor: "efectivo" },
      { nombre: "referencia", etiqueta: "Referencia (opcional)", ayuda: "N.º de transferencia, cheque, etc.", atributos: { maxlength: 80 } },
      { nombre: "notas", etiqueta: "Notas (opcional)", atributos: { maxlength: 500 } },
    ],
    textoBoton: "Registrar cobro",
    intencion: `cobro:${c.id}`,
    alRecuperar: (cobro) => { dialogo.close(); return `El cobro ${cobro.comprobante} por ${dinero(cobro.importe)}`; },
    alGuardar: async (datos, claveIdem) => {
      const error = errorImporte(datos.importe, { obligatorio: true });
      if (error) throw Object.assign(new Error(error), { campos: { importe: [error] } });
      const importe = aTexto(aCentavos(datos.importe)); // exacto, con punto o con coma decimal
      // Misma clave (UUID) en los reintentos: un cobro nunca se registra dos veces.
      const { data, repetida } = await api("POST", "/api/v1/cobros", { clave: claveIdem, cuerpo: {
        cliente_id: c.id, importe, metodo_pago: datos.metodo_pago, referencia: datos.referencia || null, notas: datos.notas || null } });
      aviso(repetida ? `El cobro ${data.comprobante} por ${dinero(data.importe)} ya había quedado registrado: no se repitió.`
        : `Cobro ${data.comprobante} registrado por ${dinero(data.importe)}.`);
      dialogo.close();
      verFicha(c.id);
    },
  });
}

function anularCobro(c, cobro, dialogo) {
  abrirFormulario({
    titulo: `Anular recibo ${cobro.comprobante}`,
    intro: "La deuda que cubría vuelve a quedar pendiente. El recibo no se borra: queda anulado en el historial.",
    campos: [{ nombre: "motivo", etiqueta: "Motivo", tipo: "textarea", requerido: true, atributos: { maxlength: 255 } }],
    textoBoton: "Anular cobro",
    intencion: `anular-cobro:${cobro.id}`,
    alRecuperar: () => { dialogo.close(); return "La anulación de este cobro"; },
    peligro: true,
    alGuardar: async (datos, claveIdem) => {
      await api("POST", `/api/v1/cobros/${cobro.id}/anular`, { cuerpo: { motivo: datos.motivo }, clave: claveIdem });
      aviso("Cobro anulado.");
      dialogo.close();
      verFicha(c.id);
    },
  });
}

const filtrar = esperar(() => { pagina = 1; cargar(); }, 300);
filtros.addEventListener("input", filtrar);
filtros.addEventListener("submit", (e) => { e.preventDefault(); filtrar.ahora(); });
if (editar) {
  const boton = document.getElementById("nuevo");
  boton.hidden = false;
  boton.addEventListener("click", () => formulario());
}
cargar();
