// Tests de la aritmética exacta del navegador (node --test). Solo desarrollo: no se entrega.
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  aCentavos, aTexto, errorCantidad, errorImporte, excedeMaximo, IMPORTE_MAXIMO_CENTAVOS, lineaCentavos, MENSAJE_MAXIMO, sumarCentavos,
} from "../../app/static/js/core/decimal.js";

test("el tope coincide con el del servidor y se avisa al superarlo", () => {
  assert.equal(aTexto(IMPORTE_MAXIMO_CENTAVOS), "999999999999.99"); // app/precision.py IMPORTE_MAXIMO
  assert.equal(excedeMaximo(aCentavos("999999999999.99")), false);
  assert.equal(excedeMaximo(aCentavos("1000000000000")), true);
  assert.equal(excedeMaximo(lineaCentavos("999999999999.99", 2)), true);
  assert.equal(excedeMaximo(null), false);
  assert.equal(errorImporte("999.999.999.999,99"), null);
  assert.equal(errorImporte("1.000.000.000.000,00"), MENSAJE_MAXIMO);
  assert.equal(errorImporte("1000000000000"), MENSAJE_MAXIMO);
});

test("errorImporte: formato, negativos y obligatorio con mensajes claros", () => {
  assert.equal(errorImporte("1500,50"), null);
  assert.equal(errorImporte(""), null);
  assert.equal(errorImporte("  ", { obligatorio: true }), "Obligatorio.");
  assert.match(errorImporte("1e3"), /Importe inválido/); // igual que el servidor
  assert.match(errorImporte("10,999"), /Importe inválido/);
  assert.match(errorImporte("1.500"), /escribí 1500, sin el punto/); // miles sin decimales
  assert.match(errorImporte("1.250.000"), /escribí 1250000, sin el punto/);
  assert.equal(errorImporte("-5"), "No puede ser negativo.");
  assert.equal(errorImporte("-5", { permitirNegativo: true }), null);
});

test("parsea formatos argentinos e internacionales a centavos exactos", () => {
  assert.equal(aCentavos("1500.50"), 150050n);
  assert.equal(aCentavos("1500,50"), 150050n);
  assert.equal(aCentavos("1.500,50"), 150050n);
  assert.equal(aCentavos("1,500.50"), 150050n);
  for (const mal of ["1.5,50", "1500.500,50", "1.500,505", "1,50.5"]) assert.equal(aCentavos(mal), null, mal);
  assert.equal(aCentavos("1500,5"), 150050n);
  assert.equal(aCentavos("1500"), 150000n);
  assert.equal(aCentavos("0,01"), 1n);
  assert.equal(aCentavos(""), 0n);
  assert.equal(aCentavos("-0,10"), -10n);
});

test("rechaza textos inválidos o con más de 2 decimales", () => {
  for (const malo of ["abc", "1.234", "10,999", "1e3", "1..5", "--1"]) assert.equal(aCentavos(malo), null, malo);
});

test("suma exacta donde el punto flotante falla", () => {
  assert.notEqual(0.1 + 0.2, 0.3);
  assert.equal(aTexto(sumarCentavos([aCentavos("0.1"), aCentavos("0.2")])), "0.30");
  const doscientos = Array.from({ length: 200 }, () => lineaCentavos("0.01", 1));
  assert.equal(aTexto(sumarCentavos(doscientos)), "2.00");
});

test("líneas e importes máximos sin pérdida", () => {
  assert.equal(aTexto(lineaCentavos("1999.99", 3)), "5999.97");
  assert.equal(aTexto(lineaCentavos("999999999999.99", 1)), "999999999999.99");
  assert.equal(aTexto(lineaCentavos("999999999999.99", 1000)), "999999999999990.00"); // BigInt: sin overflow
  assert.equal(lineaCentavos("10", 1.5), null);
  assert.equal(lineaCentavos("10", -1), null);
});

test("convierte a texto con signo y ceros", () => {
  assert.equal(aTexto(5n), "0.05");
  assert.equal(aTexto(-1n), "-0.01");
  assert.equal(aTexto(0n), "0.00");
});

test("errorCantidad: nunca corrige sola lo escrito", () => {
  for (const bien of ["1", " 12 ", "007", "1000000000"]) assert.equal(errorCantidad(bien), null, bien);
  assert.equal(errorCantidad("0", { minimo: 0 }), null);
  assert.equal(errorCantidad("0"), "Tiene que ser 1 o más.");
  assert.equal(errorCantidad(""), "Escribí la cantidad.");
  assert.equal(errorCantidad("-2"), "No puede ser negativa.");
  assert.equal(errorCantidad("1.500"), "Escribí 1500, sin el punto de los miles.");
  for (const decimal of ["2,5", "2.5", "1,", ",5"]) assert.match(errorCantidad(decimal), /sin decimales/, decimal);
  for (const otro of ["1e3", "abc", "-", "1 000"]) assert.equal(errorCantidad(otro), "Tiene que ser un número entero.", otro);
  assert.equal(errorCantidad("1000000001"), "Es demasiado grande.");
});
