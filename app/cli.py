"""Comandos de administración:  flask stock <comando>

Pensados para que el comprador opere su instalación de forma autónoma.
Ninguno recibe contraseñas por argumento (quedarían en el historial de la consola).
"""

from __future__ import annotations

import ctypes
import sys

import click
from flask import Flask, current_app
from flask.cli import AppGroup

from app.marca import NOMBRE


def _activar_colores() -> None:
    """Sin esto, la consola de Windows muestra los códigos de color como texto."""
    if sys.platform != "win32":
        return
    consola = ctypes.windll.kernel32
    salida, modo = consola.GetStdHandle(-11), ctypes.c_uint32()
    if consola.GetConsoleMode(salida, ctypes.byref(modo)):
        consola.SetConsoleMode(salida, modo.value | 4)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING


stock_cli = AppGroup("stock", help=f"Administración de {NOMBRE}.", callback=_activar_colores)


@stock_cli.command("verificar-config")
@click.option("--probar-db", is_flag=True, help="Además, intenta conectarse a MySQL.")
def verificar_config(probar_db: bool) -> None:
    """Muestra la configuración efectiva (sin secretos) y valida la conexión opcionalmente."""
    cfg = current_app.config
    url = cfg["SQLALCHEMY_DATABASE_URI"]
    click.echo(f"Versión ............ {cfg['APP_VERSION']}")
    click.echo(f"Entorno ............ {cfg['APP_ENV']}")
    click.echo(f"Carpeta instance ... {current_app.instance_path}")
    click.echo(f"Zona horaria ....... {cfg['APP_TIMEZONE']}")
    click.echo(f"Cookie segura ...... {'sí' if cfg['SESSION_COOKIE_SECURE'] else 'no'}")
    click.echo(
        "MySQL .............. "
        f"{getattr(url, 'username', '?')}@{getattr(url, 'host', '?')}:"
        f"{getattr(url, 'port', '?')}/{getattr(url, 'database', '?')}"
    )
    if probar_db:
        from app.services.salud import base_de_datos_disponible

        if base_de_datos_disponible():
            click.secho("Conexión a MySQL .. OK", fg="green")
        else:
            click.secho("Conexión a MySQL .. FALLÓ (ver instance/logs/app.log)", fg="red")
            raise SystemExit(1)


def _alembic_config():
    from alembic.config import Config

    from app.config import PROJECT_ROOT

    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.attributes["configurar_logging"] = True
    # Solo en tests: URL de migración explícita (en uso normal sale de DB_MIGRATOR_*).
    if current_app.config.get("MIGRACION_URL") is not None:
        cfg.attributes["url"] = current_app.config["MIGRACION_URL"]
        cfg.attributes["configurar_logging"] = False
    return cfg


def _aplicar_migraciones() -> None:
    from alembic import command
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, pool

    from app.config import ConfigError, build_db_url
    from app.services.esquema import triggers_bloqueados_por_binlog

    cfg = _alembic_config()
    try:
        url = cfg.attributes.get("url") or build_db_url("migrator")
    except ConfigError as exc:
        _fallar(f"No se puede migrar: {exc}")
    # MySQL no deshace un CREATE TABLE: si los triggers fallaran a mitad de camino, la base
    # quedaría incompleta y no se podría reintentar. Por eso se comprueba antes de empezar.
    with create_engine(url, poolclass=pool.NullPool).connect() as conexion:
        aplicada = MigrationContext.configure(conexion).get_current_revision()
        pendiente = aplicada != ScriptDirectory.from_config(cfg).get_current_head()
        if pendiente and triggers_bloqueados_por_binlog(conexion):
            _fallar(
                "MySQL no permite que el usuario de migraciones cree triggers (error 1419).\n"
                "Como administrador de MySQL ejecutá:\n"
                "  SET PERSIST log_bin_trust_function_creators = 1;\n"
                "y repetí el comando. No se modificó la base."
            )
    command.upgrade(cfg, "head")


@stock_cli.command("migrar")
def migrar() -> None:
    """Aplica las migraciones pendientes con el usuario DB_MIGRATOR_USER."""
    click.echo("Aplicando migraciones con el usuario de migraciones…")
    _aplicar_migraciones()
    click.secho("Esquema actualizado.", fg="green")


@stock_cli.command("estado-migracion")
def estado_migracion() -> None:
    """Muestra la versión de esquema aplicada en la base y la esperada por el código."""
    from alembic import command

    cfg = _alembic_config()
    click.echo("Versión esperada por el código:")
    command.heads(cfg)
    click.echo("Versión aplicada en la base:")
    command.current(cfg)


@stock_cli.command("sql-migracion")
@click.option(
    "--salida",
    type=click.Path(dir_okay=False, writable=True),
    help="Archivo donde guardar el SQL (por defecto se imprime en pantalla).",
)
def sql_migracion(salida: str | None) -> None:
    """Genera el SQL de las migraciones SIN conectarse a la base (para revisión)."""
    import io

    from alembic import command

    cfg = _alembic_config()
    buffer = io.StringIO()
    cfg.output_buffer = buffer
    command.upgrade(cfg, "head", sql=True)
    if salida:
        with open(salida, "w", encoding="utf-8") as archivo:
            archivo.write(buffer.getvalue())
        click.echo(f"SQL guardado en {salida}")
    else:
        click.echo(buffer.getvalue())


# Dato de la instalación -> (texto de la pregunta, valor sugerido)
PREGUNTAS_NEGOCIO: dict[str, tuple[str, str | None]] = {
    "negocio_nombre": ("Nombre del negocio", None),
    "negocio_cuit": ("CUIT (opcional, Enter para omitir)", ""),
    "moneda_codigo": ("Moneda (código ISO 4217)", "ARS"),
    "moneda_simbolo": ("Símbolo de la moneda", "$"),
}
PREGUNTAS_ADMIN: dict[str, tuple[str, str | None]] = {
    "admin_nombre": ("Nombre y apellido", None),
    "admin_email": ("Email (se usa para iniciar sesión)", None),
}


def _preguntar(preguntas: dict[str, tuple[str, str | None]]) -> dict[str, str]:
    return {
        campo: click.prompt(f"  {texto}", default=sugerido, show_default=bool(sugerido))
        for campo, (texto, sugerido) in preguntas.items()
    }


def _pedir_password() -> str:
    while True:
        password = click.prompt("  Contraseña", hide_input=True)
        if click.prompt("  Repetila", hide_input=True) == password:
            return password
        click.secho("  Las contraseñas no coinciden. Escribila de nuevo.", fg="red")


@stock_cli.command("instalar")
@click.option("--sin-migrar", is_flag=True, help="No aplicar migraciones (ya están aplicadas).")
def instalar(sin_migrar: bool) -> None:
    """Instalación limpia: esquema + datos del negocio + primer administrador.

    No carga datos de ejemplo. Se niega a ejecutarse si el sistema ya está instalado.
    """
    from app.extensions import db
    from app.services import instalacion
    from app.services.salud import base_de_datos_disponible
    from app.services.transacciones import ejecutar_transaccion

    cfg = current_app.config
    click.secho(f"== Instalación de {NOMBRE} ==", bold=True)

    if not sin_migrar:
        click.echo("1/4 Aplicando el esquema de base de datos…")
        _aplicar_migraciones()

    click.echo("2/4 Verificando conexión y permisos del usuario de la aplicación…")
    if not base_de_datos_disponible():
        _fallar("No hay conexión con MySQL usando DB_APP_USER (ver instance/logs/app.log).")
    faltantes = instalacion.permisos_de_escritura_faltantes(db.engine)
    if not faltantes:
        # Lo anterior prueba las tablas que usa la instalación; esto detecta las que agregó
        # una migración posterior (p. ej. la 0003) si no se volvió a ejecutar grants_app.
        from app.services.verificacion import permisos_faltantes_app

        with db.engine.connect() as conexion:
            faltantes = permisos_faltantes_app(conexion)
    if faltantes:
        _fallar(
            f"Al usuario de la aplicación le faltan permisos en: {'; '.join(faltantes)}.\n"
            "Ejecutá sql/grants_app.sql.template como administrador de MySQL "
            "y volvé a correr `flask stock instalar`."
        )
    if ejecutar_transaccion(instalacion.ya_instalado):
        _fallar("El sistema ya está instalado. No se modificó ningún dato.")

    click.echo("3/4 Datos del negocio")
    preguntas_negocio = PREGUNTAS_NEGOCIO | {
        "zona_horaria": ("Zona horaria", cfg["APP_TIMEZONE"]),
        "descuento_maximo": (
            "Descuento máximo de los empleados, en % (opcional: sin definirlo no pueden descontar)",
            "",
        ),
    }
    respuestas = _preguntar(preguntas_negocio)

    click.echo("4/4 Primer administrador")
    respuestas |= _preguntar(PREGUNTAS_ADMIN)
    click.echo("  Contraseña: mínimo 12 caracteres; no se muestra al escribir.")
    respuestas["admin_password"] = _pedir_password()

    from app.errors import AppError

    preguntas = preguntas_negocio | PREGUNTAS_ADMIN
    while True:
        datos = instalacion.DatosInstalacion(**respuestas)
        try:
            admin = ejecutar_transaccion(
                lambda s, d=datos: instalacion.instalar(s, d, version=cfg["APP_VERSION"])
            )
            break
        except AppError as exc:
            click.secho(f"No se instaló: {exc.message}", fg="red")
            campos = (exc.details or {}).get("campos", {})
            for campo, problema in campos.items():
                for p in problema if isinstance(problema, list) else [problema]:
                    click.secho(f"  - {campo}: {p}", fg="red")
            if not campos:
                raise SystemExit(1) from None
        click.echo("Volvé a escribir solo lo que falló:")
        respuestas |= _preguntar({c: p for c, p in preguntas.items() if c in campos})
        if "admin_password" in campos:
            respuestas["admin_password"] = _pedir_password()

    click.secho("Instalación completada.", fg="green")
    click.echo(f"  Administrador: {admin.email}")
    click.echo("  Siguiente paso recomendado: `flask stock verificar`.")


@stock_cli.command("verificar")
def verificar() -> None:
    """Chequeo integral: conexión, esquema, tablas, triggers, instalación, conciliación de
    stock, último respaldo y privilegios. Termina con error si algo falla o no se pudo comprobar.
    """
    from app.services.verificacion import ejecutar_chequeos

    chequeos = ejecutar_chequeos()
    for c in chequeos:
        click.secho(
            f"[{c.estado}] {c.nombre}: {c.detalle}",
            fg="green" if c.ok else "red" if c.verificado else "yellow",
        )
    if not all(c.ok for c in chequeos):
        raise SystemExit(1)


def _fallar(mensaje: str) -> None:
    click.secho(mensaje, fg="red")
    raise SystemExit(1)


@stock_cli.command("avisar-stock")
@click.option("--forzar", is_flag=True, help="Lo envía aunque el aviso de hoy ya haya salido.")
def avisar_stock(forzar: bool) -> None:
    """Envía el aviso de stock bajo/agotado (para programar con el Programador de tareas o cron).

    Solo envía si los avisos están activados en la configuración y hay alertas, y una vez por
    día: correrla de nuevo, o dos veces a la vez, no lo repite.
    """
    from app.errors import AppError
    from app.services import avisos
    from app.services.salida_correo import ejecutar_consola

    try:
        resultado = ejecutar_consola(lambda s: avisos.aviso_programado(s, forzar=forzar))
    except AppError as exc:
        _fallar(f"No se pudo enviar ({exc.code}): {exc.message}")
    if resultado.get("motivo"):
        click.echo(resultado["motivo"])
        return
    click.echo(
        f"Aviso de stock: {resultado['estado']}, {resultado['destinatarios']} destinatario(s), "
        f"modo {resultado['modo']}"
    )
    _informar_rechazados(resultado)


def _informar_rechazados(envio: dict) -> None:
    if envio.get("rechazados"):
        direcciones = ", ".join(r["email"] for r in envio["rechazados"])
        click.secho(f"El servidor rechazó: {direcciones}", fg="yellow")


@stock_cli.command("probar-correo")
@click.option("--para", "para", required=True, help="Dirección que recibe el correo de prueba.")
def probar_correo(para: str) -> None:
    """Envía un correo de prueba con la configuración de instance/.env.

    Respeta MAIL_MODO: con "archivo" lo guarda en instance/correos sin enviarlo, y fuera de
    producción no envía de verdad salvo MAIL_PERMITIR_ENVIO_REAL=1.
    """
    from app.errors import AppError
    from app.services import avisos, correo
    from app.services.salida_correo import ejecutar_consola

    estado = correo.estado()
    click.echo(
        f"Modo: {estado['modo']} · Servidor: {estado['servidor'] or '-'}:{estado['puerto']} "
        f"({estado['seguridad']}) · Remitente: {estado['remitente'] or '-'}"
        + (" · Proveedor: Gmail" if estado["proveedor"] == "gmail" else "")
    )
    for advertencia in estado["advertencias"]:
        click.secho(f"Atención: {advertencia}", fg="yellow")
    try:
        resultado = ejecutar_consola(lambda s: avisos.enviar_prueba(s, para, usuario_id=None))
    except AppError as exc:
        _fallar(f"No se pudo enviar ({exc.code}): {exc.message}")
    if resultado["enviado"]:
        click.secho("Correo de prueba enviado. Revisá la bandeja de entrada (y spam).", fg="green")
    elif resultado["modo"] == "archivo":
        click.secho(
            f"Modo archivo: guardado en instance/correos/{resultado['archivo']} (no se envió).",
            fg="yellow",
        )
    else:
        click.secho("MAIL_MODO=desactivado: no se envió nada.", fg="yellow")


@stock_cli.command("resumen-diario")
@click.option(
    "--fecha",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    help="Día a resumir (AAAA-MM-DD). Por defecto, ayer en la zona horaria del negocio.",
)
@click.option("--forzar", is_flag=True, help="Reenvía aunque ese día ya se haya enviado.")
def resumen_diario_cmd(fecha, forzar: bool) -> None:
    """Envía el resumen de ventas del día a los destinatarios internos configurados.

    Solo envía si está activado en Configuración. Pensado para programarse cada mañana.
    """
    from app.errors import AppError
    from app.services import resumen_diario
    from app.services.salida_correo import ejecutar_consola

    def _tx(session):
        if not resumen_diario.obtener_configuracion(session)["activo"]:
            return {"enviado": False, "motivo": "Resumen diario desactivado en la configuración."}
        dia = fecha.date() if fecha else resumen_diario.dia_por_defecto(session)
        return resumen_diario.enviar(session, dia, forzar=forzar)

    try:
        resultado = ejecutar_consola(_tx)
    except AppError as exc:
        _fallar(f"No se pudo enviar ({exc.code}): {exc.message}")
    if resultado.get("motivo"):
        click.echo(resultado["motivo"])
    for envio in resultado.get("envios", []):
        click.echo(
            f"{envio['audiencia']}: {envio['destinatarios']} destinatario(s), modo {envio['modo']}"
            f"{', enviado' if envio['enviado'] else ''}"
            f"{', NO enviado (' + envio['error'] + ')' if envio.get('error') else ''}"
        )
        _informar_rechazados(envio)
    if any(envio.get("error") for envio in resultado.get("envios", [])):
        raise SystemExit(1)


@stock_cli.command("liberar-reservas")
def liberar_reservas() -> None:
    """Libera el stock de los pedidos reservados cuyo presupuesto ya venció.

    Solo actúa si está activado en Configuración (Políticas comerciales). Los pedidos quedan
    abiertos, no se cancelan, y cada cambio va a la auditoría.
    """
    from app.services import politicas
    from app.services.transacciones import ejecutar_transaccion

    resultado = ejecutar_transaccion(politicas.liberar_reservas_vencidas)
    if not resultado["activo"]:
        click.echo("Liberar reservas vencidas está desactivado en la configuración.")
    elif not resultado["liberados"]:
        click.echo("No hay reservas vencidas.")
    else:
        click.echo(f"Reservas liberadas: {', '.join(resultado['liberados'])}")


@stock_cli.command("depurar")
@click.option("--simular", is_flag=True, help="Solo informa qué se depuraría.")
def depurar(simular: bool) -> None:
    """Aplica la retención configurada (claves de idempotencia, correos guardados, logs viejos).

    Nunca borra movimientos, ventas, compras ni auditoría.
    """
    from app.services import retencion
    from app.services.transacciones import ejecutar_transaccion

    resultado = ejecutar_transaccion(lambda s: retencion.depurar(s, simular=simular))
    titulo = "Simulación" if simular else "Depuración aplicada"
    click.echo(
        f"{titulo}: {resultado['claves_idempotencia']} clave(s) de idempotencia, "
        f"{resultado['correos_archivo']} correo(s) guardado(s), "
        f"{resultado['logs_rotados']} log(s) rotado(s)."
    )


@stock_cli.command("backup")
@click.option(
    "--destino",
    type=click.Path(file_okay=False),
    help="Carpeta donde guardar el respaldo (por defecto instance/backups).",
)
def backup(destino: str | None) -> None:
    """Respaldo completo de la base (mysqldump con el usuario DB_BACKUP_USER).

    La contraseña se pasa en un archivo temporal de opciones (no queda en la lista de
    procesos) que se borra al terminar. El respaldo se verifica antes de informar éxito.
    """
    from app.services import respaldo

    try:
        archivo = respaldo.crear(destino)
    except respaldo.RespaldoError as exc:
        _fallar(f"No se guardó ningún respaldo. {exc}")
    click.secho(f"Respaldo verificado: {archivo}", fg="green")
    click.echo("Guardá una copia fuera de este equipo (disco externo o nube privada).")


@stock_cli.command("verificar-respaldo")
@click.argument("archivo", type=click.Path(exists=True, dir_okay=False))
def verificar_respaldo(archivo: str) -> None:
    """Comprueba que un respaldo esté completo (por ejemplo, la copia del disco externo).

    Controla tablas, triggers, versión del esquema y que no esté truncado. No lo restaura.
    """
    from pathlib import Path

    from app.services import respaldo

    try:
        version = respaldo.validar(Path(archivo))
    except respaldo.RespaldoError as exc:
        _fallar(f"Respaldo NO utilizable. {exc}")
    click.secho(f"Respaldo completo (esquema {version}).", fg="green")


def register_cli(app: Flask) -> None:
    app.cli.add_command(stock_cli)
