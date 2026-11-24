from __future__ import annotations

from marshmallow import ValidationError as ErrorMarshmallow
from marshmallow import fields, validate, validates_schema

from app.schemas import EsquemaBase
from app.security.permisos import ROLES

_texto = {"validate": validate.Length(min=1, max=120)}


class LoginEsquema(EsquemaBase):
    email = fields.String(required=True, validate=validate.Length(min=3, max=190))
    password = fields.String(required=True, validate=validate.Length(min=1, max=256))


class CambiarPasswordEsquema(EsquemaBase):
    actual = fields.String(required=True, validate=validate.Length(min=1, max=256))
    nueva = fields.String(required=True, validate=validate.Length(min=1, max=256))


class UsuarioCrearEsquema(EsquemaBase):
    nombre = fields.String(required=True, **_texto)
    email = fields.Email(required=True, validate=validate.Length(max=190))
    rol = fields.String(required=True, validate=validate.OneOf(sorted(ROLES)))
    password = fields.String(required=True, validate=validate.Length(min=1, max=256))


class UsuarioActualizarEsquema(EsquemaBase):
    nombre = fields.String(**_texto)
    rol = fields.String(validate=validate.OneOf(sorted(ROLES)))
    activo = fields.Boolean(truthy={True}, falsy={False})

    @validates_schema
    def _al_menos_un_campo(self, datos, **kwargs):
        if not datos:
            raise ErrorMarshmallow("Indicá al menos un campo a modificar.")


class RestablecerPasswordEsquema(EsquemaBase):
    password = fields.String(required=True, validate=validate.Length(min=1, max=256))
