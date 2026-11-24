import logging

from app.logging_config import RedactarSecretos


def _filtrar(mensaje: str, *args) -> str:
    registro = logging.LogRecord("t", logging.INFO, __file__, 1, mensaje, args, None)
    RedactarSecretos().filter(registro)
    return registro.getMessage()


def test_redacta_password_y_tokens():
    salida = _filtrar("login password=Sup3rS3creta token: abc123 usuario=ana")
    assert "Sup3rS3creta" not in salida
    assert "abc123" not in salida
    assert "usuario=ana" in salida


def test_redacta_credenciales_en_url():
    salida = _filtrar("conectando a %s", "mysql+pymysql://stock_app:Clave#1@127.0.0.1/db")
    assert "Clave#1" not in salida
    assert "stock_app" in salida
