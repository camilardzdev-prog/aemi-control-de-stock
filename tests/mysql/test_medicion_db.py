"""La medición del informe compara consultas equivalentes y no pisa bases existentes."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from app.services import stock
from devtools import medir_informe
from tests.mysql.conftest import url_test

pytestmark = pytest.mark.mysql


def test_se_detiene_si_la_base_ya_existe(url_base_temporal, monkeypatch):
    repetido = medir_informe.secrets.token_hex(6)
    monkeypatch.setattr(medir_informe.secrets, "token_hex", lambda _n: repetido)
    servidor = create_engine(url_test(), isolation_level="AUTOCOMMIT")
    nombre = medir_informe.crear_base(servidor)
    try:
        with servidor.connect() as c:
            c.execute(text(f"CREATE TABLE `{nombre}`.ajena (id INT)"))
        with pytest.raises(ProgrammingError, match="database exists"):
            medir_informe.crear_base(servidor)
        with servidor.connect() as c:
            assert c.execute(text(f"SHOW TABLES FROM `{nombre}`")).all() == [("ajena",)]
    finally:
        medir_informe.borrar_base(servidor, nombre)
        servidor.dispose()


def test_las_dos_consultas_devuelven_lo_mismo(url_base_temporal):
    motor = create_engine(url_base_temporal)
    try:
        with motor.connect() as c:
            medir_informe.cargar(c, 900)
            for dias, ventas in ((1, 30), (30, 900)):
                desde = medir_informe.ULTIMO_DIA - timedelta(days=dias - 1)
                limites = stock.rango_utc(desde, medir_informe.ULTIMO_DIA, medir_informe.ZONA)
                antes = c.execute(medir_informe.consulta_anterior(*limites)).all()
                despues = c.execute(medir_informe.consulta_actual(*limites)).all()
                assert len(antes) == ventas
                assert antes == despues
    finally:
        motor.dispose()
