// Caché de datos de referencia que cambian poco (categorías) para no pedirlos en cada página.
//
// - Vive en sessionStorage: se pierde al cerrar la pestaña y no la comparten otras sesiones.
// - Vence a los 5 minutos y se borra al cerrar sesión (olvidarCache en core/panel.js).
// - Si el navegador no permite sessionStorage (modo privado estricto), se usa solo memoria.
// - Nunca guarda datos sensibles: solo id y nombre de categorías activas.
import { api } from "./api.js";

const PREFIJO = "aemicode.cache.";
const VIGENCIA_MS = 5 * 60 * 1000;
const enCurso = new Map();

function leer(clave, ahora) {
  try {
    const guardado = JSON.parse(sessionStorage.getItem(PREFIJO + clave) || "null");
    if (guardado && ahora - guardado.t < VIGENCIA_MS && Array.isArray(guardado.datos)) return guardado.datos;
  } catch {
    // sin almacenamiento o dato corrupto: se vuelve a pedir
  }
  return null;
}

function guardar(clave, datos, ahora) {
  try {
    sessionStorage.setItem(PREFIJO + clave, JSON.stringify({ t: ahora, datos }));
  } catch {
    // almacenamiento lleno o bloqueado: alcanza con la memoria
  }
}

/**
 * Devuelve el valor en caché o lo obtiene con `obtener` (una sola vez aunque lo pidan
 * varias partes de la página al mismo tiempo).
 */
export async function enCache(clave, obtener, { ahora = Date.now() } = {}) {
  const vigente = leer(clave, ahora);
  if (vigente) return vigente;
  if (!enCurso.has(clave)) {
    enCurso.set(clave, (async () => {
      try {
        const datos = await obtener();
        guardar(clave, datos, ahora);
        return datos;
      } finally {
        enCurso.delete(clave);
      }
    })());
  }
  return enCurso.get(clave);
}

export function olvidarCache(clave) {
  try {
    if (clave) sessionStorage.removeItem(PREFIJO + clave);
    else for (const k of Object.keys(sessionStorage)) if (k.startsWith(PREFIJO)) sessionStorage.removeItem(k);
  } catch {
    // nada que borrar
  }
}

/** Categorías activas, como [{id, nombre}], ordenadas por nombre. */
export function categorias() {
  return enCache("categorias", async () => {
    const { data } = await api("GET", "/api/v1/categorias?activo=1&por_pagina=100&orden=nombre");
    return data.map(({ id, nombre }) => ({ id, nombre }));
  });
}
