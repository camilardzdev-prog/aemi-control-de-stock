<#
.SYNOPSIS
  Ejecuta una tarea de mantenimiento de Aemi Control de Stock y deja constancia en instance\logs.

.DESCRIPTION
  Lo usan las tareas que crea registrar_tareas.ps1 (Programador de tareas de Windows).
  También se puede ejecutar a mano para probar una tarea:

    powershell -NoProfile -ExecutionPolicy Bypass -File tareas\windows\ejecutar.ps1 -Comando verificar

  - backup, avisar-stock, resumen-diario, liberar-reservas, depurar, verificar:
      corren "flask stock <comando>" y agregan la salida a instance\logs\tareas.log
  - servidor:
      inicia la aplicación (python wsgi.py, Waitress) y agrega la salida a
      instance\logs\servidor.log. Queda en ejecución hasta que se detenga.

  No recibe ni muestra contraseñas: la configuración se lee de instance\.env.
  Devuelve el código de salida del comando (0 = correcto).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("backup", "avisar-stock", "resumen-diario", "liberar-reservas", "depurar", "verificar", "servidor")]
    [string]$Comando
)

$ErrorActionPreference = "Stop"
$Raiz = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $Raiz ".venv\Scripts\python.exe"
$Flask = Join-Path $Raiz ".venv\Scripts\flask.exe"
$Logs = Join-Path $Raiz "instance\logs"
$Utf8 = New-Object System.Text.UTF8Encoding($false)

function Write-Linea([string]$Archivo, [string]$Texto) {
    $marca = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    [System.IO.File]::AppendAllText($Archivo, "[$marca] $Texto`r`n", $Utf8)
}

if (-not (Test-Path $Python)) {
    Write-Error "No se encontró el entorno de Python en $Raiz\.venv (ver docs\INSTALACION.md)."
    exit 2
}
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
Set-Location $Raiz
$env:PYTHONIOENCODING = "utf-8"

if ($Comando -eq "servidor") {
    $log = Join-Path $Logs "servidor.log"
    Write-Linea $log "inicio del servidor"
    # cmd /c redirige la salida tal cual (UTF-8) sin las conversiones de PowerShell 5.1.
    & cmd.exe /d /c "`"$Python`" wsgi.py >> `"$log`" 2>&1"
    $codigo = $LASTEXITCODE
    Write-Linea $log "el servidor se detuvo (código $codigo)"
    exit $codigo
}

$log = Join-Path $Logs "tareas.log"
Write-Linea $log "inicio: $Comando"
& cmd.exe /d /c "`"$Flask`" stock $Comando >> `"$log`" 2>&1"
$codigo = $LASTEXITCODE
Write-Linea $log "fin: $Comando (código $codigo)"
exit $codigo
