<#
.SYNOPSIS
  Crea (o quita) las tareas programadas de Aemi Control de Stock en el Programador de tareas.

.DESCRIPTION
  Tareas que crea, dentro de la carpeta "\aemicode-stock\" del Programador de tareas:

    respaldo        todos los días a las 02:30   flask stock backup
    depuracion      domingos a las 03:30         flask stock depurar
    reservas        todos los días a las 00:15   flask stock liberar-reservas
    resumen-diario  todos los días a las 07:00   flask stock resumen-diario (el de ayer)
    aviso-stock     todos los días a las 08:00   flask stock avisar-stock
    servidor        al iniciar Windows           python wsgi.py  (solo con -IncluirServidor)

  Se ejecutan con la cuenta de Windows que corre este script, aunque nadie haya iniciado
  sesión, y sin guardar su contraseña (inicio de sesión S4U). Si el equipo estaba apagado
  a la hora programada, la tarea corre apenas pueda. El resumen diario, el aviso de stock
  y la liberación de reservas vencidas solo actúan si están activados en Configuración.

  Requiere PowerShell "Ejecutar como administrador". No descarga ni instala nada.

.EXAMPLE
  .\registrar_tareas.ps1 -Simular                    # muestra lo que haría, sin cambiar nada
.EXAMPLE
  .\registrar_tareas.ps1 -IncluirServidor            # tareas + arranque del sistema con Windows
.EXAMPLE
  .\registrar_tareas.ps1 -HoraResumen 06:30          # cambia un horario (vuelve a registrar)
.EXAMPLE
  .\registrar_tareas.ps1 -Quitar                     # elimina todas las tareas de Aemi Control de Stock
#>
[CmdletBinding()]
param(
    [string]$Carpeta = "aemicode-stock",
    [string]$HoraRespaldo = "02:30",
    [string]$HoraDepuracion = "03:30",
    [string]$HoraReservas = "00:15",
    [string]$HoraResumen = "07:00",
    [string]$HoraAvisoStock = "08:00",
    [switch]$IncluirServidor,
    [switch]$Quitar,
    [switch]$Simular
)

$ErrorActionPreference = "Stop"
$Raiz = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Ejecutor = Join-Path $PSScriptRoot "ejecutar.ps1"
$RutaTareas = "\$Carpeta\"
$Usuario = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }

function Test-Hora([string]$Nombre, [string]$Valor) {
    if ($Valor -notmatch '^([01]\d|2[0-3]):[0-5]\d$') {
        throw "$Nombre debe tener el formato HH:MM (24 h). Recibido: '$Valor'"
    }
    return [datetime]::ParseExact($Valor, "HH:mm", $null)
}

$tareas = @(
    @{ Nombre = "respaldo"; Comando = "backup"; Cuando = "Diaria $HoraRespaldo"
       Disparador = { New-ScheduledTaskTrigger -Daily -At (Test-Hora "HoraRespaldo" $HoraRespaldo) } },
    @{ Nombre = "depuracion"; Comando = "depurar"; Cuando = "Domingos $HoraDepuracion"
       Disparador = { New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At (Test-Hora "HoraDepuracion" $HoraDepuracion) } },
    @{ Nombre = "reservas"; Comando = "liberar-reservas"; Cuando = "Diaria $HoraReservas"
       Disparador = { New-ScheduledTaskTrigger -Daily -At (Test-Hora "HoraReservas" $HoraReservas) } },
    @{ Nombre = "resumen-diario"; Comando = "resumen-diario"; Cuando = "Diaria $HoraResumen"
       Disparador = { New-ScheduledTaskTrigger -Daily -At (Test-Hora "HoraResumen" $HoraResumen) } },
    @{ Nombre = "aviso-stock"; Comando = "avisar-stock"; Cuando = "Diaria $HoraAvisoStock"
       Disparador = { New-ScheduledTaskTrigger -Daily -At (Test-Hora "HoraAvisoStock" $HoraAvisoStock) } }
)
if ($IncluirServidor) {
    $tareas += @{ Nombre = "servidor"; Comando = "servidor"; Cuando = "Al iniciar Windows"
                  Disparador = { New-ScheduledTaskTrigger -AtStartup } }
}

# Valida los horarios antes de tocar nada.
foreach ($t in $tareas) { $null = & $t.Disparador }

if ($Simular) {
    Write-Host "Simulación: no se cambia nada. Carpeta del Programador: $RutaTareas  Usuario: $Usuario"
    Write-Host "Proyecto: $Raiz"
    if ($Quitar) {
        Write-Host "Se quitarían todas las tareas de $RutaTareas"
    } else {
        $tareas | ForEach-Object { [pscustomobject]@{ Tarea = $_.Nombre; Cuando = $_.Cuando; Ejecuta = "ejecutar.ps1 -Comando $($_.Comando)" } } |
            Format-Table -AutoSize | Out-String | Write-Host
    }
    exit 0
}

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Error "Abrí PowerShell con 'Ejecutar como administrador' y volvé a correr este script."
    exit 1
}

if ($Quitar) {
    $existentes = Get-ScheduledTask -TaskPath $RutaTareas -ErrorAction SilentlyContinue
    foreach ($e in $existentes) {
        Unregister-ScheduledTask -TaskName $e.TaskName -TaskPath $RutaTareas -Confirm:$false
        Write-Host "Quitada: $RutaTareas$($e.TaskName)"
    }
    if (-not $existentes) { Write-Host "No había tareas en $RutaTareas" }
    exit 0
}

if (-not (Test-Path (Join-Path $Raiz ".venv\Scripts\flask.exe"))) {
    Write-Error "No se encontró $Raiz\.venv (instalá el sistema antes de programar tareas)."
    exit 1
}

$principal = New-ScheduledTaskPrincipal -UserId $Usuario -LogonType S4U -RunLevel Limited
foreach ($t in $tareas) {
    $argumentos = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$Ejecutor`" -Comando $($t.Comando)"
    $accion = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argumentos -WorkingDirectory $Raiz
    if ($t.Nombre -eq "servidor") {
        # Sin límite de duración y con reinicio automático si se detiene por un error.
        $ajustes = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
            -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    } else {
        $ajustes = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
            -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries
    }
    Register-ScheduledTask -TaskName $t.Nombre -TaskPath $RutaTareas -Action $accion `
        -Trigger (& $t.Disparador) -Principal $principal -Settings $ajustes -Force `
        -Description "Aemi Control de Stock: $($t.Comando) ($($t.Cuando))" | Out-Null
    Write-Host "Registrada: $RutaTareas$($t.Nombre)  ($($t.Cuando))"
}
Write-Host ""
Write-Host "Listo. Probá una tarea ahora con:  Start-ScheduledTask -TaskPath '$RutaTareas' -TaskName respaldo"
Write-Host "Resultados en: $Raiz\instance\logs\tareas.log"
