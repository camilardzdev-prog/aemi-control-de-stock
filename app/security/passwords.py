"""Contraseñas: hash Argon2id y política mínima.

Política (alineada con NIST SP 800-63B): se prioriza el largo y se rechazan contraseñas
obvias, en lugar de exigir combinaciones arbitrarias de símbolos.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

LARGO_MINIMO = 12
LARGO_MAXIMO = 128

# Lista corta de contraseñas/patrones triviales (se compara en minúsculas).
TRIVIALES = frozenset(
    {
        "123456789012",
        "contraseña123",
        "contrasena123",
        "password1234",
        "administrador",
        "admin1234567",
        "qwertyuiopas",
        "aemicodestock",
        "aemicontroldestock",
        "stockmanager",
    }
)

# Argon2id con los parámetros por defecto de argon2-cffi (RFC 9106, perfil de baja memoria).
_hasher = PasswordHasher()


def problemas_politica(password: str, *, email: str = "", nombre: str = "") -> list[str]:
    problemas: list[str] = []
    if len(password) < LARGO_MINIMO:
        problemas.append(f"Debe tener al menos {LARGO_MINIMO} caracteres.")
    if len(password) > LARGO_MAXIMO:
        problemas.append(f"No puede superar {LARGO_MAXIMO} caracteres.")
    minuscula = password.lower()
    if minuscula in TRIVIALES or len(set(password)) < 5:
        problemas.append("Es demasiado predecible.")
    usuario_email = email.split("@", 1)[0].lower()
    if (usuario_email and len(usuario_email) >= 4 and usuario_email in minuscula) or (
        nombre and len(nombre) >= 4 and nombre.lower() in minuscula
    ):
        problemas.append("No puede contener tu nombre ni tu email.")
    return problemas


def hashear(password: str) -> str:
    return _hasher.hash(password)


def verificar(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def necesita_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)
