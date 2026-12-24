"""La medición solo puede borrar la base que creó."""

from __future__ import annotations

import pytest

from devtools import medir_informe


@pytest.mark.parametrize(
    "nombre",
    [
        "aemicode_stock",
        "aemicode_stock_test_1a2b3c4d",
        "aemicode_stock_test_medicion_",
        "aemicode_stock_test_medicion_1a2b3c4d5e6f`; DROP DATABASE x; --",
    ],
)
def test_no_borra_una_base_ajena(nombre):
    with pytest.raises(RuntimeError, match="no la creó este programa"):
        medir_informe.borrar_base(None, nombre)
