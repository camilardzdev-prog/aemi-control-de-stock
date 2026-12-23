import pytest

from app.services import respaldo


@pytest.mark.parametrize(
    "modo", ["ok", "truncado", "error", "sin_tablas", "sustitucion", "repetida", "continuacion"]
)
def test_publicacion(tmp_path, monkeypatch, modo):
    monkeypatch.setenv("DB_NAME", "demo")

    def volcar(base, archivo):
        assert not list(tmp_path.glob("*.sql"))
        nombres = sorted(respaldo.TABLAS_ESPERADAS)
        if modo in ("sustitucion", "continuacion"):
            nombres.remove("cobros")
            nombres.append("extra")
        if modo == "repetida":
            nombres.append("ventas")
        tablas = "".join(f"CREATE TABLE `{nombre}` ();\n" for nombre in nombres)
        if modo == "continuacion":
            tablas += "x" * 65536 + "CREATE TABLE `cobros` ();\n"
        archivo.write_text(
            ("" if modo == "sin_tablas" else tablas)
            + ("" if modo == "truncado" else "-- Dump completed on 2026")
        )
        if modo == "error":
            raise OSError("interrupción")

    monkeypatch.setattr(respaldo, "_volcar", volcar)
    if modo == "ok":
        assert respaldo.crear(str(tmp_path)).is_file()
    else:
        with pytest.raises(OSError if modo == "error" else respaldo.RespaldoError):
            respaldo.crear(str(tmp_path))
        assert not list(tmp_path.iterdir())
