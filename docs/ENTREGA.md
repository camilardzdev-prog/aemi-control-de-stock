# Entrega del sistema

Qué recibe el negocio comprador, qué tiene que poner de su parte y cómo comprobar que la
instalación quedó completa y es independiente.

## Qué incluye el paquete

- La aplicación (`app/`), las migraciones de la base (`migrations/`), plantillas SQL de
  usuarios y permisos de MySQL (`sql/*.sql.template`) y el punto de arranque (`wsgi.py`).
- `requirements.lock`: dependencias de Python con versiones y hashes fijados.
- `.env.example`: plantilla de configuración, **sin ningún valor real**.
- Scripts de tareas programadas y de arranque como servicio (`tareas/`).
- Instalador y desinstalador para Windows (`instalador/`). No incluye Python ni MySQL: los baja de
  sus editores.
- Documentación (`docs/`), `README.md`, `CHANGELOG.md`, `VERSION` y `LICENSE`.

## Qué NO incluye (y no debe incluir)

- Ninguna base de datos, respaldo, imagen ni dato de otro negocio.
- Ningún archivo `.env`, contraseña, clave, token ni cuenta de correo.
- Ningún usuario creado: el primer administrador lo crea el negocio con
  `flask stock instalar`.
- Herramientas de desarrollo y tests del proveedor.

El paquete se arma con una lista blanca y un control automático que rechaza la entrega si
encuentra archivos o datos sensibles; viene acompañado de su suma SHA-256 para comprobar
que llegó completo.

## Qué pone el negocio

| Qué | Detalle | Dónde se explica |
|---|---|---|
| Equipo | Windows 10/11 o Linux, siempre encendido en horario de uso | `INSTALACION.md` |
| Python 3.12 y MySQL 8 | Instalados y administrados por el negocio | `INSTALACION.md` |
| Configuración | `instance/.env` con sus propias contraseñas y `SECRET_KEY` | `INSTALACION.md` |
| Correo (opcional) | Cuenta SMTP del negocio (Gmail/Workspace u otro proveedor) | `INSTALACION.md`, `.env.example` |
| Respaldos fuera del equipo | Disco externo o nube privada del negocio | `BACKUPS.md` |
| HTTPS (solo si se accede desde Internet) | Servidor web y certificado del negocio | `SERVICIO.md` |

Todas las credenciales son del negocio y quedan solo en su equipo. El proveedor del
sistema no necesita ni conserva acceso a la instalación, a la base ni a las cuentas.

## Orden de puesta en marcha

1. `docs/INSTALACION.md`: entorno, base, usuarios de MySQL, esquema y primer administrador.
2. `flask stock verificar`: todo en OK.
3. Correo (opcional): completar `MAIL_*` en `instance/.env` y probar con
   `flask stock probar-correo --para <email>`.
4. `docs/SERVICIO.md`: arranque automático y tareas programadas.
5. Configuración en el sistema: destinatarios de avisos de stock y del resumen diario.
6. Primer respaldo manual (`flask stock backup`) y copia fuera del equipo.

## Lista de control de aceptación

- [ ] `flask stock verificar` termina sin fallas.
- [ ] El administrador ingresa, crea un producto, registra una venta y la anula.
- [ ] Un empleado ingresa y **no** ve costos ni márgenes.
- [ ] `flask stock backup` genera un respaldo verificado; hay una copia fuera del equipo.
- [ ] Se probó una restauración en una base aparte (ver `BACKUPS.md`).
- [ ] El correo de prueba llega (si se usa correo) y el resumen diario muestra costos solo
      a quien corresponde.
- [ ] Las tareas programadas figuran en el Programador de tareas (o en cron) y
      `instance/logs/tareas.log` registra su primera ejecución con código 0.
- [ ] El sistema vuelve a estar disponible después de reiniciar el equipo.
- [ ] `instance/.env` tiene permisos solo para la cuenta que ejecuta el sistema.

## Funcionamiento autónomo

Una vez instalado, el sistema no requiere intervención del proveedor:

- Actualizaciones de esquema con migraciones incluidas (`ACTUALIZACION.md`).
- Respaldo, depuración y avisos programados en el propio equipo (`SERVICIO.md`).
- Diagnóstico integral con `flask stock verificar`.
- Retención de datos auxiliares configurable desde **Configuración**.

Soporte, mantenimiento y actualizaciones posteriores a la entrega se rigen por lo que
establezca la licencia y el acuerdo comercial vigentes.

## Licencia

Las condiciones de uso del sistema son **únicamente** las del archivo `LICENSE` que viene
en el paquete, junto con el acuerdo comercial que el negocio haya firmado con el titular.
Este documento es una guía técnica: no reemplaza, no amplía ni interpreta esas condiciones,
y ante cualquier diferencia prevalece `LICENSE`.

Lo que conviene que el negocio revise en `LICENSE` antes de instalar:

- **Alcance:** quién puede usar el sistema y para qué.
- **Instalaciones:** en cuántos equipos o bases de datos se puede instalar.
- **Soporte y actualizaciones:** si están incluidos, por cuánto tiempo y por qué medio.
- **Responsabilidades:** qué corresponde al titular y qué al negocio (por ejemplo,
  equipos, respaldos y credenciales, que son siempre del negocio, ver arriba).

Garantías técnicas del paquete, independientes de la licencia:

- Cada paquete se genera solo con una licencia comercial: el empaquetado se niega si `LICENSE`
  no tiene la línea «Tipo de licencia: comercial».
- El paquete viene con su suma SHA-256, que el titular entrega por un canal separado.
  Comprobala antes de instalar (ver `ACTUALIZACION.md`, «Verificar la integridad del
  paquete»). Si no coincide, no instales y pedí un paquete nuevo.
- El sistema funciona sin conexión con el titular: no le envía datos, no consulta
  licencias en línea ni requiere activación. Lo único que sale del equipo son los correos
  que el propio negocio configure, por su servidor SMTP.
