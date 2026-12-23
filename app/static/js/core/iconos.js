// Iconos que dibuja JavaScript: indicadores y productos sin foto. Siempre acompañan a un texto,
// así que el lector de pantalla los ignora. Los del menú están en templates/_iconos.html.
const TRAZOS = {
  alerta: "M12 3l9 16H3zM12 10v4M12 17h.01",
  agotado: "M12 3l8 4.5v9L12 21l-8-4.5v-9zM9 9.5l6 5M15 9.5l-6 5",
  anulada: "M12 3a9 9 0 100 18 9 9 0 000-18zM8.5 8.5l7 7M15.5 8.5l-7 7",
  dinero: "M12 3v18M16 7h-6a3 3 0 000 6h4a3 3 0 010 6H7",
  inventario: "M3 21V9l9-5 9 5v12M7 21v-8h10v8M7 17h10",
  margen: "M3 17l6-6 4 4 8-9M15 6h6v6",
  producto: "M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9",
  ticket: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
  unidades: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  ventas: "M6 7h12l-1 13H7zM9 7a3 3 0 016 0",
};

export function icono(nombre) {
  const crear = (etiqueta, atributos) => {
    const el = document.createElementNS("http://www.w3.org/2000/svg", etiqueta);
    for (const [clave, valor] of Object.entries(atributos)) el.setAttribute(clave, valor);
    return el;
  };
  const svg = crear("svg", { class: "icono", viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false" });
  svg.append(crear("path", { d: TRAZOS[nombre] }));
  return svg;
}
