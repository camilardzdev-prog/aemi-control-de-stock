"""El nombre del producto sale de un solo lugar y no queda el anterior a la vista."""

from __future__ import annotations

from pathlib import Path

from app import marca

APP = Path(__file__).resolve().parents[2] / "app"


def test_las_plantillas_toman_el_nombre_de_marca():
    for plantilla in (APP / "templates").rglob("*.*"):
        texto = plantilla.read_text(encoding="utf-8")
        assert "aemicode" not in texto.lower(), plantilla.name
        assert marca.NOMBRE not in texto, f"{plantilla.name}: usar marca.NOMBRE"


def test_el_nombre_se_ve_en_la_pestana_y_en_el_encabezado(client):
    html = client.get("/login").get_data(as_text=True)
    assert f"<title>Iniciar sesión · {marca.NOMBRE}</title>" in html
    assert marca.NOMBRE_CORTO in html and marca.RUBRO in html
