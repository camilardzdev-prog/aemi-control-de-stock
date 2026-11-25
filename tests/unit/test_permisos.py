"""Matriz de permisos y política de acceso por defecto (sin base de datos)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.security.auth import API_PUBLICOS
from app.security.permisos import PERMISOS, ROLES

RAIZ = Path(__file__).resolve().parents[2]


def test_empleado_tiene_exactamente_los_permisos_acordados():
    assert ROLES["empleado"] == {
        "productos.ver",
        "ventas.registrar",
        "ventas.ver",
        "compras.registrar",
        "proveedores.ver",
        "clientes.ver",
        "pedidos.ver",
        "pedidos.registrar",
    }


@pytest.mark.parametrize(
    "permiso",
    [
        "productos.ver_costos",
        "ventas.anular",
        "stock.ajustar",
        "informes.ver",
        "informes.exportar",
        "importacion.ejecutar",
        "usuarios.administrar",
        "configuracion.administrar",
        "backups.administrar",
    ],
)
def test_empleado_no_tiene_permisos_restringidos(permiso):
    assert permiso not in ROLES["empleado"]


def test_admin_tiene_todos_los_permisos():
    assert ROLES["admin"] == set(PERMISOS)


def test_documentacion_de_permisos_sincronizada():
    doc = (RAIZ / "docs" / "PERMISOS.md").read_text(encoding="utf-8")
    documentados = set(re.findall(r"`([a-z_]+\.[a-z_]+)`", doc))
    assert set(PERMISOS) <= documentados, set(PERMISOS) - documentados


def _rutas_api(app):
    for regla in app.url_map.iter_rules():
        if regla.rule.startswith("/api/") and regla.endpoint not in API_PUBLICOS:
            for metodo in sorted(regla.methods - {"HEAD", "OPTIONS"}):
                yield regla, metodo


def test_toda_la_api_exige_sesion(app):
    """Acceso denegado por defecto: ninguna ruta de la API (salvo las públicas) responde
    sin sesión. Si se agrega una ruta nueva, queda protegida automáticamente."""
    app.config["WTF_CSRF_ENABLED"] = False  # aislar el control de sesión del de CSRF
    cliente = app.test_client()
    revisadas = 0
    for regla, metodo in _rutas_api(app):
        url = re.sub(r"<(?:int:)?[^>]+>", "1", regla.rule)
        resp = cliente.open(url, method=metodo, json={})
        assert resp.status_code == 401, f"{metodo} {regla.rule} -> {resp.status_code}"
        revisadas += 1
    assert revisadas >= 7


def test_rutas_de_usuarios_exigen_permiso_de_administracion(app):
    for regla in app.url_map.iter_rules():
        if regla.rule.startswith("/api/v1/usuarios"):
            vista = app.view_functions[regla.endpoint]
            assert getattr(vista, "permiso_requerido", None) == "usuarios.administrar", regla.rule


def test_roles_del_modelo_y_de_la_matriz_coinciden():
    from app.models.usuario import ROLES as ROLES_DB
    from app.security.permisos import ETIQUETAS_ROL

    assert set(ROLES_DB) == set(ROLES) == set(ETIQUETAS_ROL)
    assert ROLES_DB[:2] == ("admin", "empleado")  # el ENUM solo se amplía al final


@pytest.mark.parametrize("rol", ["empleado", "caja", "deposito", "auditor"])
def test_solo_el_administrador_ve_costos_y_administra(rol):
    for permiso in (
        "productos.ver_costos",
        "compras.ver",
        "compras.anular",
        "precios.editar",
        "ventas.credito",
        "cobros.anular",
        "usuarios.administrar",
        "configuracion.administrar",
    ):
        assert permiso not in ROLES[rol], (rol, permiso)


def test_permisos_de_los_roles_nuevos():
    assert ROLES["caja"] == {
        "productos.ver",
        "ventas.registrar",
        "ventas.ver",
        "clientes.ver",
        "cuentas.ver",
        "cobros.registrar",
    }
    assert {"compras.registrar", "stock.ajustar", "movimientos.ver"} <= ROLES["deposito"]
    assert not {"ventas.registrar", "ventas.anular"} & ROLES["deposito"]
    escritura = {p for p in PERMISOS if p.split(".")[1] not in ("ver", "exportar")}
    assert not ROLES["auditor"] & escritura  # el auditor solo lee
