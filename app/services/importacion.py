"""Importación de productos desde Excel o CSV: revisión y confirmación.

- Solo crea productos. Una fila idéntica a lo guardado se saltea (``sin_cambios``), sin mirar el
  stock; si algún dato difiere, se informa como error.
- Las filas con el mismo nombre son variantes de un producto, que entra completo o no entra.
- Qué textos son iguales lo decide MySQL (``ClavesDeLaBase``): así la revisión informa lo mismo
  que después permite la confirmación.
- Confirmar exige el mismo archivo de la revisión (SHA-256) y vuelve a validar contra la base.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from marshmallow import ValidationError
from sqlalchemy import Select, select, text
from sqlalchemy.orm import Session

from app.errors import ConflictoError, NoEncontradoError, ValidacionError
from app.models import Categoria, Importacion, Presentacion, Producto, Variante
from app.schemas import Dinero
from app.schemas.catalogo import MAX_STOCK, PATRON_CODIGO_BARRAS, PATRON_SKU
from app.services import auditoria, catalogo
from app.services.planillas import TablaLeida
from app.tiempo import ahora_utc

# (columna, obligatoria, descripción para la plantilla)
COLUMNAS = [
    (
        "nombre",
        True,
        "Nombre del producto. Filas con el mismo nombre son variantes de un mismo producto.",
    ),
    ("sku", True, "Código interno único (letras, dígitos y . _ - /)."),
    (
        "precio_compra",
        True,
        "Costo unitario: 1500,50, 1500.50 o 1.500,50. Sin decimales, 1500 (no 1.500).",
    ),
    ("precio_venta", True, "Precio de venta, escrito igual que el costo."),
    ("descripcion", False, "Texto libre (opcional)."),
    ("categoria", False, "Nombre de una categoría existente (o se crea si se elige esa opción)."),
    ("codigo_barras", False, "Código de barras (opcional, único)."),
    (
        "atributos",
        False,
        "Para variantes: clave=valor separados por ';' (ej. talle=M; color=Negro).",
    ),
    ("stock_minimo", False, "Entero ≥ 0 (por defecto 0)."),
    (
        "stock_inicial",
        False,
        "Entero ≥ 0 (por defecto 0). Se registra como movimiento de stock. "
        "También se acepta stock_actual, como lo exporta el sistema.",
    ),
]
OBLIGATORIAS = {c for c, obligatoria, _ in COLUMNAS if obligatoria}
ALIAS = {
    "precio_de_compra": "precio_compra",
    "costo": "precio_compra",
    "precio_de_venta": "precio_venta",
    "precio": "precio_venta",
    "codigo_de_barras": "codigo_barras",
    "ean": "codigo_barras",
    "stock_min": "stock_minimo",
    "stock": "stock_inicial",
    "stock_actual": "stock_inicial",
    "producto": "nombre",
}
_SKU = re.compile(PATRON_SKU)
_CODIGO = re.compile(PATRON_CODIGO_BARRAS)
MAX_ERRORES_GUARDADOS = 1000

MSJ_SKU_EXISTENTE = "Ya existe en el sistema (la importación no modifica productos existentes)."
MSJ_SKU_DISTINTO = (
    "Ya existe en el sistema con otro dato en: {campos}. "
    "La importación no modifica productos existentes."
)
MSJ_NOMBRE_EXISTENTE = (
    "Ya existe un producto con ese nombre (la importación solo crea productos nuevos)."
)
MSJ_GRUPO_CON_ERRORES = "No se importa: el mismo producto tiene errores en la fila {fila}."


def huella(contenido: bytes) -> str:
    return hashlib.sha256(contenido).hexdigest()


def normalizar_encabezado(texto: str) -> str:
    sin_acentos = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    clave = re.sub(r"[^a-z0-9]+", "_", sin_acentos.strip().lower()).strip("_")
    return ALIAS.get(clave, clave)


# ------------------------------------------------------------------ estructuras
@dataclass
class ErrorFila:
    fila: int
    columna: str | None
    mensaje: str

    def a_dict(self) -> dict:
        return {"fila": self.fila, "columna": self.columna, "mensaje": self.mensaje}


@dataclass
class FilaImportada:
    numero: int
    datos: dict
    errores: list[ErrorFila] = field(default_factory=list)
    sin_cambios: bool = False  # ya está cargada igual

    def error(self, columna: str | None, mensaje: str) -> None:
        self.errores.append(ErrorFila(self.numero, columna, mensaje))


@dataclass
class Grupo:
    clave: str
    nombre: str
    filas: list[FilaImportada]
    descripcion: str | None = None
    categoria: str | None = None
    clave_categoria: str | None = None
    tiene_variantes: bool = False

    @property
    def valido(self) -> bool:
        return not any(f.errores for f in self.filas)


@dataclass
class Resultado:
    grupos: list[Grupo]
    categorias_a_crear: dict[str, str]  # clave -> nombre
    categorias: dict[str, int]  # clave -> id de las que ya existen
    filas_total: int
    filas_sin_cambios: int

    @property
    def errores(self) -> list[ErrorFila]:
        return sorted(
            (e for g in self.grupos for f in g.filas for e in f.errores), key=lambda e: e.fila
        )

    @property
    def grupos_validos(self) -> list[Grupo]:
        return [g for g in self.grupos if g.valido]

    @property
    def filas_validas(self) -> int:
        return sum(len(g.filas) for g in self.grupos_validos)

    @property
    def filas_con_error(self) -> int:
        return self.filas_total - self.filas_validas - self.filas_sin_cambios

    def resumen(self, *, muestra: int = 20) -> dict:
        validos = self.grupos_validos
        errores = self.errores
        usadas = {g.clave_categoria for g in validos}
        return {
            "filas_total": self.filas_total,
            "filas_validas": self.filas_validas,
            "filas_con_error": self.filas_con_error,
            "filas_sin_cambios": self.filas_sin_cambios,
            "productos_a_crear": len(validos),
            "variantes_a_crear": sum(len(g.filas) for g in validos),
            "unidades_iniciales": sum(
                f.datos.get("stock_inicial", 0) for g in validos for f in g.filas
            ),
            "precios_en_cero": sum(not f.datos["precio_venta"] for g in validos for f in g.filas),
            "categorias_a_crear": sorted(
                nombre for clave, nombre in self.categorias_a_crear.items() if clave in usadas
            ),
            "errores": [e.a_dict() for e in errores[:MAX_ERRORES_GUARDADOS]],
            "errores_omitidos": max(0, len(errores) - MAX_ERRORES_GUARDADOS),
            "muestra": [
                {
                    "nombre": g.nombre,
                    "categoria": g.categoria,
                    "variantes": [
                        {
                            k: f.datos.get(k)
                            for k in (
                                "sku",
                                "atributos",
                                "precio_compra",
                                "precio_venta",
                                "stock_inicial",
                            )
                        }
                        for f in g.filas
                    ],
                }
                for g in validos[:muestra]
            ],
        }


# ------------------------------------------------------------------ encabezados
def mapear_encabezados(encabezados: list[str]) -> dict[str, int]:
    indices: dict[str, int] = {}
    desconocidos, repetidos = [], []
    validas = {c for c, _, _ in COLUMNAS}
    for indice, original in enumerate(encabezados):
        if not original.strip():
            desconocidos.append(f"(columna {indice + 1} sin nombre)")
            continue
        clave = normalizar_encabezado(original)
        if clave not in validas:
            desconocidos.append(original)
        elif clave in indices:
            repetidos.append(original)
        else:
            indices[clave] = indice
    faltantes = sorted(OBLIGATORIAS - set(indices))
    if desconocidos or repetidos or faltantes:
        problemas = (
            ("faltan", faltantes),
            ("no se reconocen", desconocidos),
            ("están repetidas", repetidos),
        )
        detalle = "; ".join(f"{texto}: {', '.join(cols)}" for texto, cols in problemas if cols)
        raise ValidacionError(
            f"Revisá las columnas del archivo. {detalle[0].upper()}{detalle[1:]}.",
            code="encabezados_invalidos",
            details={
                "desconocidos": desconocidos,
                "repetidos": repetidos,
                "faltantes": faltantes,
                "esperados": [c for c, _, _ in COLUMNAS],
            },
        )
    return indices


# ------------------------------------------------------------------ valores
def _texto(valor: Any) -> str | None:
    if valor is None:
        return None
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)  # p. ej. un SKU numérico leído de Excel
    texto = str(valor).strip()
    return texto or None


def _entero(valor: Any) -> int:
    if valor is None:
        return 0
    if isinstance(valor, bool):
        raise ValueError
    if isinstance(valor, float):
        if not valor.is_integer():
            raise ValueError
        valor = int(valor)
    if isinstance(valor, str):
        if not re.fullmatch(r"\d+", valor.strip()):
            raise ValueError
        valor = int(valor.strip())
    if not isinstance(valor, int) or not 0 <= valor <= MAX_STOCK:
        raise ValueError
    return valor


_IMPORTE = re.compile(r"-?[0-9]{1,15}(?:[.,][0-9]{0,2})?")
_IMPORTE_CON_MILES = re.compile(r"-?[0-9]{1,3}(?:(?:\.[0-9]{3})+,|(?:,[0-9]{3})+\.)[0-9]{0,2}")


def leer_importe(valor: Any) -> Decimal:
    """Como en las pantallas (``errorImporte`` en decimal.js): "1.000,50" vale y "1.000", que
    podría ser mil o uno, se rechaza. Lanza ValidationError."""
    if isinstance(valor, str):
        texto = re.sub(r"\s", "", valor)
        if _IMPORTE_CON_MILES.fullmatch(texto):
            decimal = max(texto.rfind(","), texto.rfind("."))
            valor = re.sub(r"[.,]", "", texto[:decimal]) + "." + texto[decimal + 1 :]
        elif re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+", texto):
            sin_puntos = texto.replace(".", "")
            raise ValidationError(
                f"Importe inválido: escribí {sin_puntos}, sin el punto de los miles."
            )
        elif not _IMPORTE.fullmatch(texto):
            raise ValidationError("Importe inválido: usá hasta 2 decimales (ej. 1500,50).")
        else:
            valor = texto
    return Dinero().deserialize(valor)


def texto_atributos(atributos: dict | None) -> str:
    """Inversa de ``parsear_atributos``: lo que separa va con una barra invertida adelante."""

    def escapar(texto: str, especiales: str) -> str:
        return re.sub(especiales, lambda m: "\\" + m[0], texto)

    return "; ".join(
        f"{escapar(k, _ESPECIALES)}={escapar(v, _ESPECIALES.replace('=', ''))}"
        for k, v in (atributos or {}).items()
    )


_ESPECIALES = r"[\\;\n=]"


def _partir_atributos(texto: str) -> list[tuple[str, str | None]]:
    """Pares (clave, valor) sin las barras; valor None si falta el "="."""
    pares: list[tuple[str, str | None]] = []
    clave, actual = None, ""
    for parte in [*re.findall(r"\\[\\;\n=]|.", texto, re.DOTALL), ";"]:
        if parte in (";", "\n"):
            if clave is not None or actual.strip():
                pares.append((actual, None) if clave is None else (clave, actual))
            clave, actual = None, ""
        elif parte == "=" and clave is None:
            clave, actual = actual, ""
        else:
            actual += parte[-1]
    return pares


def parsear_atributos(texto: str | None) -> dict | None:
    if not texto:
        return None
    atributos: dict[str, str] = {}
    for clave, valor in _partir_atributos(texto):
        if valor is None:
            raise ValueError(
                "Usá el formato clave=valor separados por ';' (ej. talle=M; color=Negro)."
            )
        clave, valor = clave.strip(), valor.strip()
        if not 1 <= len(clave) <= 30 or not 1 <= len(valor) <= 60:
            raise ValueError("Cada clave admite hasta 30 caracteres y cada valor hasta 60.")
        if clave.lower() in atributos:
            raise ValueError(f"El atributo '{clave}' está repetido.")
        atributos[clave.lower()] = valor
    if len(atributos) > 10:
        raise ValueError("Máximo 10 atributos.")
    return atributos or None


def _leer_fila(numero: int, valores: list[Any], indices: dict[str, int]) -> FilaImportada:
    crudo = {col: valores[i] for col, i in indices.items()}
    fila = FilaImportada(numero, {})
    error = fila.error

    nombre = _texto(crudo.get("nombre"))
    if not nombre:
        error("nombre", "Obligatorio.")
    elif len(nombre) > 160:
        error("nombre", "Máximo 160 caracteres.")
    fila.datos["nombre"] = nombre

    sku = _texto(crudo.get("sku"))
    if not sku:
        error("sku", "Obligatorio.")
    elif not _SKU.match(sku):
        error("sku", "Formato inválido: letras, dígitos y . _ - / (máx. 64).")
    fila.datos["sku"] = sku

    for columna in ("precio_compra", "precio_venta"):
        valor = crudo.get(columna)
        if valor is None:
            error(columna, "Obligatorio.")
            continue
        try:
            fila.datos[columna] = leer_importe(valor)
        except ValidationError as exc:
            error(columna, exc.messages[0] if isinstance(exc.messages, list) else str(exc.messages))

    descripcion = _texto(crudo.get("descripcion"))
    if descripcion and len(descripcion) > 5000:
        error("descripcion", "Máximo 5000 caracteres.")
    fila.datos["descripcion"] = descripcion

    categoria = _texto(crudo.get("categoria"))
    if categoria and len(categoria) > 80:
        error("categoria", "Máximo 80 caracteres.")
    fila.datos["categoria"] = categoria

    codigo = _texto(crudo.get("codigo_barras"))
    if codigo and not _CODIGO.match(codigo):
        error("codigo_barras", "Formato inválido (letras, dígitos y guiones, máx. 64).")
    fila.datos["codigo_barras"] = codigo

    try:
        fila.datos["atributos"] = parsear_atributos(_texto(crudo.get("atributos")))
    except ValueError as exc:
        error("atributos", str(exc))

    for columna in ("stock_minimo", "stock_inicial"):
        try:
            fila.datos[columna] = _entero(crudo.get(columna))
        except ValueError:
            error(columna, "Debe ser un entero mayor o igual a 0.")
    return fila


# ------------------------------------------------------------------ comparación
class ClavesDeLaBase:
    """Clave de comparación de un texto: dos textos la comparten si para MySQL son iguales.

    Reproducir la collation en Python (acentos, ñ, ß, ligaduras) sería otra fuente de
    diferencias con los índices únicos: la agrupación la hace el servidor, en una consulta.
    """

    def __init__(self, session: Session, textos: Iterable[str | None]):
        unicos = sorted({t for t in textos if t})
        self._claves: dict[str, str] = {}
        if not unicos:
            return
        filas = session.execute(
            text(
                "SELECT t.i, MIN(t.i) OVER (PARTITION BY t.v COLLATE utf8mb4_0900_ai_ci) "
                "FROM JSON_TABLE(:textos, '$[*]' COLUMNS (i FOR ORDINALITY, "
                "v VARCHAR(255) CHARACTER SET utf8mb4 PATH '$' ERROR ON ERROR)) AS t"
            ),
            {"textos": json.dumps(unicos)},
        )
        self._claves = {unicos[i - 1]: unicos[primero - 1] for i, primero in filas}

    def __call__(self, texto: str | None) -> str | None:
        return self._claves[texto] if texto else None


# ------------------------------------------------------------------ validación completa
LARGOS = {"sku": 64, "codigo_barras": 64, "nombre": 160, "categoria": 80}


@dataclass
class DatosDeLaBase:
    """Lo que ya existe y coincide con el archivo, expresado en claves de comparación."""

    claves: ClavesDeLaBase
    existentes: dict[str, dict]  # por SKU, con las columnas de la planilla
    codigos: set[str]
    codigos_de_bultos: set[str]
    nombres: set[str]
    categorias: dict[str, Categoria]

    def clave(self, campo: str, valor: str | None) -> str | None:
        # Un valor más largo que la columna ya tiene su error: se compara tal cual.
        return valor if valor is None or len(valor) > LARGOS[campo] else self.claves(valor)

    def clave_de(self, fila: FilaImportada, campo: str) -> str | None:
        return self.clave(campo, fila.datos.get(campo))


def _consultar_base(session: Session, filas: list[FilaImportada]) -> DatosDeLaBase:
    buscados = {
        campo: {v for f in filas if (v := f.datos.get(campo)) and len(v) <= largo}
        for campo, largo in LARGOS.items()
    }

    def existentes(columna, valores: set[str]) -> set[str]:
        return set(session.scalars(select(columna).where(columna.in_(valores))))

    guardadas = [
        {
            "nombre": producto.nombre,
            "sku": variante.sku,
            "precio_compra": variante.precio_compra,
            "precio_venta": variante.precio_venta,
            "descripcion": producto.descripcion,
            "categoria": categoria,
            "codigo_barras": variante.codigo_barras,
            "atributos": variante.atributos,
            "stock_minimo": variante.stock_minimo,
        }
        for variante, producto, categoria in session.execute(
            select(Variante, Producto, Categoria.nombre)
            .join(Producto, Producto.id == Variante.producto_id)
            .outerjoin(Categoria, Categoria.id == Producto.categoria_id)
            .where(Variante.sku.in_(buscados["sku"]))
        )
    ]
    skus = {g["sku"] for g in guardadas}
    codigos = existentes(Variante.codigo_barras, buscados["codigo_barras"])
    codigos_de_bultos = existentes(Presentacion.codigo_barras, buscados["codigo_barras"])
    nombres = existentes(Producto.nombre, buscados["nombre"])
    categorias = session.scalars(
        select(Categoria).where(Categoria.nombre.in_(buscados["categoria"]))
    ).all()
    guardados = skus | codigos | codigos_de_bultos | nombres | {c.nombre for c in categorias}
    claves = ClavesDeLaBase(session, guardados.union(*buscados.values()))
    return DatosDeLaBase(
        claves=claves,
        existentes={claves(g["sku"]): g for g in guardadas},
        codigos={claves(v) for v in codigos},
        codigos_de_bultos={claves(v) for v in codigos_de_bultos},
        nombres={claves(v) for v in nombres},
        categorias={claves(c.nombre): c for c in categorias},
    )


def _marcar_repetidos_en_el_archivo(filas: list[FilaImportada], base: DatosDeLaBase) -> None:
    for campo, etiqueta in (("sku", "SKU"), ("codigo_barras", "código de barras")):
        vistos: dict[str, int] = {}
        for fila in filas:
            clave = base.clave_de(fila, campo)
            if not clave:
                continue
            if clave in vistos:
                fila.error(
                    campo,
                    f"{etiqueta} repetido en el archivo (ya está en la fila {vistos[clave]}).",
                )
            vistos.setdefault(clave, fila.numero)


def _comparable(valor: Any) -> Any:
    # Excel cambia los saltos de línea y la lectura quita los espacios de los bordes.
    return "\n".join(valor.split("\r\n")).strip() or None if isinstance(valor, str) else valor


def _comparar_con_lo_guardado(
    filas: list[FilaImportada], base: DatosDeLaBase, columnas: Iterable[str]
) -> None:
    for fila in filas:
        guardada = base.existentes.get(base.clave_de(fila, "sku") or "")
        if guardada is None:
            continue
        if fila.errores:
            fila.error("sku", MSJ_SKU_EXISTENTE)
            continue
        distintas = [
            c
            for c in columnas
            if c in guardada
            and (_comparable(fila.datos.get(c)) or None) != (_comparable(guardada[c]) or None)
        ]
        if distintas:
            fila.error("sku", MSJ_SKU_DISTINTO.format(campos=", ".join(distintas)))
        else:
            fila.sin_cambios = True


def _agrupar_por_producto(filas: list[FilaImportada], base: DatosDeLaBase) -> list[Grupo]:
    grupos: dict[str, Grupo] = {}
    for fila in filas:
        nombre = fila.datos.get("nombre")
        # Sin nombre no se sabe a qué producto pertenece: cada fila queda en su propio grupo.
        clave = base.clave("nombre", nombre) if nombre else f"__sin_nombre_{fila.numero}"
        grupos.setdefault(clave, Grupo(clave, nombre or "", [])).filas.append(fila)
    for grupo in grupos.values():
        primera = grupo.filas[0]
        grupo.descripcion = primera.datos.get("descripcion")
        grupo.categoria = primera.datos.get("categoria")
        grupo.clave_categoria = base.clave("categoria", grupo.categoria)
        grupo.tiene_variantes = len(grupo.filas) > 1 or any(
            f.datos.get("atributos") for f in grupo.filas
        )
    return list(grupos.values())


def _validar_coherencia(grupo: Grupo, base: DatosDeLaBase) -> None:
    """Las filas de un producto comparten descripción y categoría."""
    primera = grupo.filas[0].numero
    for fila in grupo.filas:
        descripcion = fila.datos.get("descripcion")
        if (
            descripcion
            and grupo.descripcion
            and descripcion.casefold() != grupo.descripcion.casefold()
        ):
            fila.error("descripcion", f"Distinto de la fila {primera} del mismo producto.")
        if (
            fila.datos.get("categoria")
            and grupo.categoria
            and base.clave_de(fila, "categoria") != grupo.clave_categoria
        ):
            fila.error("categoria", f"Distinto de la fila {primera} del mismo producto.")


def _validar_variantes(grupo: Grupo) -> None:
    """Cada variante de un producto necesita una combinación de atributos propia."""
    if not grupo.tiene_variantes:
        return
    combinaciones: dict[tuple, int] = {}
    for fila in grupo.filas:
        atributos = fila.datos.get("atributos")
        if not atributos:
            fila.error("atributos", "Las variantes de un producto necesitan atributos.")
            continue
        combinacion = tuple(sorted((k, v.casefold()) for k, v in atributos.items()))
        if combinacion in combinaciones:
            fila.error("atributos", f"Misma combinación que la fila {combinaciones[combinacion]}.")
        combinaciones.setdefault(combinacion, fila.numero)


def _validar_contra_la_base(grupo: Grupo, base: DatosDeLaBase) -> None:
    for fila in grupo.filas:
        if base.clave_de(fila, "sku") in base.existentes:
            continue  # ya informada al compararla
        codigo = base.clave_de(fila, "codigo_barras")
        if codigo in base.codigos:
            fila.error("codigo_barras", "Ya existe en el sistema.")
        elif codigo in base.codigos_de_bultos:
            fila.error("codigo_barras", "Ya lo usa una presentación (bulto).")
        if grupo.clave in base.nombres:
            fila.error("nombre", MSJ_NOMBRE_EXISTENTE)


def _validar_categoria(grupo: Grupo, base: DatosDeLaBase, *, crear_categorias: bool) -> None:
    if not grupo.nombre or not grupo.categoria:
        return
    categoria = base.categorias.get(grupo.clave_categoria)
    if categoria is not None and not categoria.activo:
        grupo.filas[0].error("categoria", "La categoría está desactivada.")
    elif categoria is None and not crear_categorias:
        grupo.filas[0].error(
            "categoria", "La categoría no existe (podés elegir crearla al importar)."
        )


def _marcar_grupo_incompleto(grupo: Grupo) -> None:
    """Un producto se importa completo: avisa en las filas sanas si otra tiene errores."""
    con_error = [f.numero for f in grupo.filas if f.errores]
    if not con_error:
        return
    for fila in grupo.filas:
        if not fila.errores:
            fila.error(None, MSJ_GRUPO_CON_ERRORES.format(fila=con_error[0]))


def validar(session: Session, tabla: TablaLeida, *, crear_categorias: bool) -> Resultado:
    indices = mapear_encabezados(tabla.encabezados)
    filas = [_leer_fila(numero, valores, indices) for numero, valores in tabla.filas]
    base = _consultar_base(session, filas)

    _marcar_repetidos_en_el_archivo(filas, base)
    _comparar_con_lo_guardado(filas, base, indices)
    nuevas = [f for f in filas if not f.sin_cambios]
    grupos = _agrupar_por_producto(nuevas, base)
    categorias_a_crear: dict[str, str] = {}
    for grupo in grupos:
        if grupo.nombre:
            _validar_coherencia(grupo, base)
            _validar_variantes(grupo)
        _validar_contra_la_base(grupo, base)
        _validar_categoria(grupo, base, crear_categorias=crear_categorias)
        _marcar_grupo_incompleto(grupo)
        if grupo.nombre and grupo.categoria and grupo.clave_categoria not in base.categorias:
            categorias_a_crear.setdefault(grupo.clave_categoria, grupo.categoria)
    return Resultado(
        grupos,
        categorias_a_crear,
        {k: c.id for k, c in base.categorias.items()},
        filas_total=len(filas),
        filas_sin_cambios=len(filas) - len(nuevas),
    )


# ------------------------------------------------------------------ registro y confirmación
def nombre_seguro(nombre: str) -> str:
    base = re.split(r"[\\/]", nombre or "archivo")[-1]
    return (base or "archivo")[:255]


def registrar_previsualizacion(
    session: Session,
    *,
    nombre_archivo: str,
    hash_archivo: str,
    resultado: Resultado,
    usuario_id: int,
) -> Importacion:
    resumen = resultado.resumen()
    importacion = Importacion(
        usuario_id=usuario_id,
        archivo_nombre=nombre_seguro(nombre_archivo),
        hash_archivo=hash_archivo,
        filas_total=resumen["filas_total"],
        filas_ok=resumen["filas_validas"],
        filas_error=resumen["filas_con_error"],
        errores={
            "errores": resumen["errores"],
            "categorias_a_crear": resumen["categorias_a_crear"],
        },
    )
    session.add(importacion)
    session.flush()
    session.refresh(importacion)
    return importacion


def ya_importado(session: Session, hash_archivo: str) -> bool:
    return (
        session.scalar(
            select(Importacion.id).where(
                Importacion.hash_archivo == hash_archivo, Importacion.estado == "confirmada"
            )
        )
        is not None
    )


def bloquear(session: Session, importacion_id: int) -> Importacion:
    importacion = session.get(
        Importacion, importacion_id, with_for_update=True, populate_existing=True
    )
    if importacion is None:
        raise NoEncontradoError("La importación no existe.")
    return importacion


def confirmar(
    session: Session,
    importacion_id: int,
    tabla: TablaLeida,
    hash_archivo: str,
    *,
    crear_categorias: bool,
    omitir_filas_con_error: bool,
    usuario_id: int,
) -> tuple[Importacion, dict]:
    importacion = bloquear(session, importacion_id)
    if importacion.estado != "previsualizada":
        raise ConflictoError(
            f"La importación ya fue {importacion.estado}.", code="importacion_cerrada"
        )
    if importacion.hash_archivo != hash_archivo:
        raise ConflictoError(
            "El archivo no es el mismo que se previsualizó. Volvé a generar la vista previa.",
            code="archivo_distinto",
        )
    if ya_importado(session, hash_archivo):
        raise ConflictoError(
            "Este archivo ya fue importado anteriormente.", code="archivo_ya_importado"
        )

    resultado = validar(session, tabla, crear_categorias=crear_categorias)
    resumen = resultado.resumen(muestra=0)
    if resultado.errores and not omitir_filas_con_error:
        raise ValidacionError(
            "El archivo tiene errores: no se importó nada.",
            code="importacion_con_errores",
            details={"errores": resumen["errores"], "filas_con_error": resumen["filas_con_error"]},
        )
    if not resultado.grupos_validos:
        raise ValidacionError("No hay productos nuevos para importar.", code="nada_para_importar")

    categorias = dict(resultado.categorias)
    for clave, nombre in resultado.categorias_a_crear.items():
        if nombre in resumen["categorias_a_crear"]:
            categoria = catalogo.crear_categoria(session, {"nombre": nombre}, actor_id=usuario_id)
            categorias[clave] = categoria.id

    creados = 0
    for grupo in resultado.grupos_validos:
        catalogo.crear_producto(
            session,
            {
                "nombre": grupo.nombre,
                "descripcion": grupo.descripcion,
                "categoria_id": categorias.get(grupo.clave_categoria),
                "tiene_variantes": grupo.tiene_variantes,
                "variantes": [
                    {
                        "sku": f.datos["sku"],
                        "codigo_barras": f.datos.get("codigo_barras"),
                        "atributos": f.datos.get("atributos"),
                        "precio_compra": f.datos["precio_compra"],
                        "precio_venta": f.datos["precio_venta"],
                        "stock_minimo": f.datos.get("stock_minimo", 0),
                        "stock_inicial": f.datos.get("stock_inicial", 0),
                    }
                    for f in grupo.filas
                ],
            },
            actor_id=usuario_id,
            origen=("importacion", importacion.id),
        )
        creados += 1

    importacion.estado = "confirmada"
    importacion.confirmada_en = ahora_utc()
    importacion.filas_ok = resultado.filas_validas
    importacion.filas_error = resultado.filas_con_error
    importacion.errores = {
        "errores": resumen["errores"],
        "categorias_creadas": resumen["categorias_a_crear"],
    }
    session.flush()
    resultado_final = {
        "productos_creados": creados,
        "variantes_creadas": resultado.filas_validas,
        "filas_omitidas": resultado.filas_con_error,
        "filas_sin_cambios": resultado.filas_sin_cambios,
        "categorias_creadas": resumen["categorias_a_crear"],
        "unidades_iniciales": resumen["unidades_iniciales"],
    }
    auditoria.registrar(
        session,
        "importacion.confirmar",
        "importacion",
        importacion.id,
        despues={"archivo": importacion.archivo_nombre, **resultado_final},
        usuario_id=usuario_id,
    )
    return importacion, resultado_final


def descartar(session: Session, importacion_id: int, *, usuario_id: int) -> Importacion:
    importacion = bloquear(session, importacion_id)
    if importacion.estado != "previsualizada":
        raise ConflictoError(
            f"La importación ya fue {importacion.estado}.", code="importacion_cerrada"
        )
    importacion.estado = "descartada"
    auditoria.registrar(
        session, "importacion.descartar", "importacion", importacion.id, usuario_id=usuario_id
    )
    return importacion


def serializar(importacion: Importacion) -> dict:
    return {
        "id": importacion.id,
        "archivo": importacion.archivo_nombre,
        "estado": importacion.estado,
        "filas_total": importacion.filas_total,
        "filas_validas": importacion.filas_ok,
        "filas_con_error": importacion.filas_error,
        "creado_en": importacion.creado_en,
        "confirmada_en": importacion.confirmada_en,
        "usuario_id": importacion.usuario_id,
    }


def consulta() -> Select[Any]:
    return select(Importacion).order_by(Importacion.id.desc())
