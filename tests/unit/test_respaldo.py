import pytest

from app.services import esquema, respaldo


def _trigger(nombre, tabla, momento, evento):
    return (
        "/*!50003 CREATE*/ /*!50017 DEFINER=`demo`@`localhost`*/ /*!50003 TRIGGER "
        f"`{nombre}` {momento} {evento} ON `{tabla}` FOR EACH ROW SET @a = 1 */;;\n"
    )


@pytest.mark.parametrize(
    "modo",
    [
        "ok",
        "truncado",
        "error",
        "sin_tablas",
        "sustitucion",
        "repetida",
        "continuacion",
        "sin_triggers",
        "falta_un_trigger",
        "trigger_repetido",
        "trigger_en_otra_tabla",
        "trigger_dentro_de_un_dato",
        "sin_version",
        "cierre_dentro_de_un_dato",
    ],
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
        triggers = [_trigger(n, *d) for n, d in sorted(esquema.TRIGGERS.items())]
        if modo == "sin_triggers":  # lo que hace mysqldump sin el privilegio TRIGGER
            triggers = []
        if modo in ("falta_un_trigger", "trigger_dentro_de_un_dato"):
            triggers.pop()
        if modo == "trigger_dentro_de_un_dato":
            triggers.append("x" * 65536 + _trigger("trg_ventas_bu", "ventas", "BEFORE", "UPDATE"))
        if modo == "trigger_repetido":
            triggers.append(triggers[0])
        if modo == "trigger_en_otra_tabla":
            triggers[-1] = _trigger("trg_ventas_bu", "compras", "BEFORE", "UPDATE")
        version = "INSERT INTO `alembic_version` (`version_num`) VALUES ('0003');\n"
        cierre = "-- Dump completed on 2026"
        if modo == "cierre_dentro_de_un_dato":
            cierre = "x" * 65536 + cierre
        archivo.write_text(
            ("" if modo == "sin_tablas" else tablas)
            + ("" if modo == "sin_version" else version)
            + "".join(triggers)
            + ("" if modo == "truncado" else cierre)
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


def test_un_respaldo_de_un_esquema_anterior_dice_que_hay_que_renovarlo(tmp_path):
    archivo = tmp_path / "viejo.sql"
    archivo.write_text(
        "CREATE TABLE `ventas` ();\n"
        "INSERT INTO `alembic_version` VALUES ('0001');\n"
        "-- Dump completed on 2026"
    )
    with pytest.raises(respaldo.RespaldoError, match="esquema 0001 y el sistema usa el .*backup"):
        respaldo.validar(archivo)
