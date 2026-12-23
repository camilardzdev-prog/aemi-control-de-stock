// Tema y menú elegidos en este dispositivo. Se carga en el <head> antes que los estilos y sin
// "defer" a propósito: así la página nunca se dibuja primero en oscuro y después en claro.
// Los botones que cambian estas preferencias están en core/panel.js.
(() => {
  const VALORES = { tema: "claro", menu: "contraido" }; // cualquier otro valor es el predeterminado
  for (const [clave, valor] of Object.entries(VALORES)) {
    try {
      if (localStorage.getItem(`aemicode.${clave}`) === valor) document.documentElement.dataset[clave] = valor;
    } catch {
      // almacenamiento bloqueado: queda lo predeterminado
    }
  }
})();
