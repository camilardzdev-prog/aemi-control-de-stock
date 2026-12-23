"""Antes de migrar se comprueba que MySQL deje crear los triggers (error 1419)."""

from __future__ import annotations

import pytest

from app.services.esquema import triggers_bloqueados_por_binlog


class ConexionSimulada:
    def __init__(self, binlog, confiar, permisos):
        self.variables, self.permisos = (binlog, confiar), permisos

    def execute(self, _sql):
        return self

    def one(self):
        return self.variables

    def scalars(self, _sql):
        return self

    def all(self):
        return self.permisos


SIN_SUPER = ["GRANT USAGE ON *.* TO `m`@`h`", "GRANT ALL PRIVILEGES ON `negocio`.* TO `m`@`h`"]


@pytest.mark.parametrize(
    ("binlog", "confiar", "permisos", "bloqueado"),
    [
        (1, 0, SIN_SUPER, True),
        (1, 1, SIN_SUPER, False),
        (0, 0, SIN_SUPER, False),
        (1, 0, ["GRANT ALL PRIVILEGES ON *.* TO `root`@`h`"], False),
        (1, 0, ["GRANT SUPER ON *.* TO `m`@`h`"], False),
    ],
)
def test_triggers_bloqueados_por_binlog(binlog, confiar, permisos, bloqueado):
    assert triggers_bloqueados_por_binlog(ConexionSimulada(binlog, confiar, permisos)) is bloqueado
