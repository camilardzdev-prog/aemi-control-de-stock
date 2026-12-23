"""Qué se sabe de una entrega según lo que respondió el servidor (SMTP simulado)."""

from __future__ import annotations

import pytest

from app.services import correo
from tests.smtp_simulado import ServidorSMTP


@pytest.fixture
def smtp(app):
    creados = []

    def crear(**opciones):
        servidor = ServidorSMTP(**opciones)
        creados.append(servidor)
        servidor.configurar(app)
        return servidor

    yield crear
    for servidor in creados:
        servidor.cerrar()


def _enviar(app, *para):
    with app.app_context():
        return correo.enviar(correo.Mensaje(list(para), "Asunto", "texto"))


def test_aceptado_por_todos(app, smtp):
    servidor = smtp()
    r = _enviar(app, "a@example.com", "b@example.com")
    assert (r.estado, r.enviado, r.aceptados, r.rechazados) == ("enviado", True, 2, ())
    assert servidor.recibidos == [["a@example.com", "b@example.com"]]


def test_entrega_parcial_informa_a_quien_rechazo(app, smtp):
    servidor = smtp(rechazados=["b@example.com"])
    r = _enviar(app, "a@example.com", "b@example.com", "c@example.com")
    assert (r.estado, r.enviado, r.destinatarios, r.aceptados) == ("parcial", True, 3, 2)
    assert r.rechazados == (("b@example.com", 550),)
    assert r.detalle()["rechazados"] == [{"email": "b@example.com", "codigo": 550}]
    assert servidor.recibidos == [["a@example.com", "c@example.com"]]


@pytest.mark.parametrize(
    ("opciones", "code", "incierto", "recibidos"),
    [
        ({"rechazados": ["a@example.com"]}, "destinatario_rechazado", False, 0),
        ({"corte": "antes_de_data"}, "sin_conexion_smtp", False, 0),
        ({"corte": "rechaza_data"}, "mensaje_rechazado", False, 0),
        ({"corte": "durante_data"}, "entrega_incierta", True, 0),
        ({"corte": "tras_data"}, "entrega_incierta", True, 1),  # llegó, pero no se supo
    ],
)
def test_fallo_confirmado_o_incierto(app, smtp, opciones, code, incierto, recibidos):
    servidor = smtp(**opciones)
    with pytest.raises(correo.CorreoNoDisponibleError) as exc:
        _enviar(app, "a@example.com")
    assert (exc.value.code, exc.value.incierto) == (code, incierto)
    assert len(servidor.recibidos) == recibidos


def test_sin_servidor_es_un_fallo_confirmado(app, smtp):
    smtp().cerrar()
    with pytest.raises(correo.CorreoNoDisponibleError) as exc:
        _enviar(app, "a@example.com")
    assert (exc.value.code, exc.value.incierto) == ("sin_conexion_smtp", False)


def test_error_al_despedirse_no_deshace_la_entrega(app, smtp):
    servidor = smtp(corte="quit")
    assert _enviar(app, "a@example.com").estado == "enviado"
    assert len(servidor.recibidos) == 1
