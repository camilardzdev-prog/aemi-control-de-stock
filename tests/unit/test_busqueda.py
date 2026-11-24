"""Criterio FULLTEXT de la búsqueda: solo palabras indexables, sin operadores del usuario."""

from __future__ import annotations

import pytest

from app.services.busqueda import criterio_fulltext


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("remera", "+remera*"),
        ("Remera Azul", "+remera* +azul*"),
        ("remera de algodón", "+remera* +algodón*"),  # "de": corta y vacía para InnoDB
        ("the remera with", "+remera*"),  # palabras vacías de InnoDB
        ("remera remera", "+remera*"),
        ('+buzo* -lana ("x" @3 ~sin)', "+buzo* +lana* +sin*"),  # operadores descartados
        ("REM-00123", "+rem* +00123*"),
        ("50%", None),
        ("ab", None),
        ("  ", None),
        ("", None),
    ],
)
def test_criterio_fulltext(texto, esperado):
    assert criterio_fulltext(texto) == esperado
