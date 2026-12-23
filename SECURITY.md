# Seguridad

## Versión con soporte

Solo la rama `main`. Es un proyecto de portfolio y no hay versiones anteriores con soporte.

## Cómo avisar de una vulnerabilidad

No abras un issue público. Usá el reporte privado de GitHub: pestaña **Security** del repositorio y
botón **Report a vulnerability**
([enlace directo](https://github.com/camilardzdev-prog/aemi-control-de-stock/security/advisories/new)).

Conviene incluir:

- qué parte del sistema afecta y qué podría hacer alguien con esa falla;
- los pasos para reproducirla, con datos ficticios;
- la versión o el commit, el sistema operativo y la versión de MySQL.

No incluyas contraseñas, archivos `.env` ni datos de un negocio real. Probá solo en tu propia
instalación.

Los límites que ya se conocen están en el [README](README.md#límites) y en
[PERMISOS](docs/PERMISOS.md).

## In English

Only `main` is supported. Please do not open a public issue: report vulnerabilities privately through
the **Security** tab, **Report a vulnerability**. Include what is affected, how to reproduce it with
fictitious data, and the commit. Do not send passwords, `.env` files or real business data.
