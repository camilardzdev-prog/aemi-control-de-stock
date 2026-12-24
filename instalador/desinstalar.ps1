<#
.SYNOPSIS
  Quita Aemi Control de Stock. Conserva los datos y los respaldos, salvo que se pida borrarlos.

.DESCRIPTION
  Se abre con doble clic en Desinstalar.cmd, dentro de la carpeta instalada.
  - Sin opciones: hace un último respaldo y quita el servicio, las tareas, el acceso directo y el
    programa. Quedan las carpetas instance (configuración, imágenes y respaldos) y mysql (la base).
    Al volver a instalar en la misma carpeta, el sistema recupera todo.
  - Con -BorrarDatos: borra también eso, después de escribir BORRAR TODO. No se puede deshacer.
  No desinstala Python ni MySQL: pueden usarlos otros programas.
#>
[CmdletBinding()]
param([switch]$BorrarDatos)

. (Join-Path $PSScriptRoot "comun.ps1")
$Destino = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

try {
    $inst = Read-Instalacion $Destino
    if (-not $inst) { throw "Esta carpeta no la creó el instalador: no se quita nada. Abrí Desinstalar.cmd desde la carpeta instalada." }
    if (-not $inst.modo_prueba -and -not (Test-Administrador)) { Start-ComoAdministrador $PSCommandPath $PSBoundParameters }

    Write-Host ""
    Write-Host "Quitar $Producto de $Destino" -ForegroundColor White
    if ($BorrarDatos) {
        Write-Host "Se van a borrar las ventas, el stock, las imágenes y TODOS los respaldos de esta carpeta." -ForegroundColor Red
        Write-Host "No se puede deshacer. Si querés conservar algo, copiá antes $Destino\instance\backups."
        if ((Read-Host "Para confirmar, escribí BORRAR TODO") -cne "BORRAR TODO") { Write-Host "No se cambió nada."; exit 1 }
    } elseif (-not $inst.modo_prueba -and (Read-Host "Se conservan los datos y los respaldos. ¿Seguimos? (S/N)") -notmatch '^\s*[sS]') {
        Write-Host "No se cambió nada."; exit 1
    }
    Set-Location $Destino
    if (Test-Path "$Destino\instance\logs") { $script:Registro = "$Destino\instance\logs\instalacion.log" }
    $flask = "$Destino\.venv\Scripts\flask.exe"

    if (-not $BorrarDatos -and $inst.completa -and (Test-Path -LiteralPath $flask)) {
        Write-Paso "Último respaldo"
        Start-MySQL $Destino $inst
        $null = Invoke-Programa $flask @("stock", "backup") "No se pudo hacer el último respaldo. No se quitó nada"
    }

    Write-Paso "Detener el sistema"
    Stop-Servidor $Destino $inst
    if ($inst.base_lista) { Stop-MySQL $Destino $inst }

    Write-Paso "Quitar servicio, tareas y acceso directo"
    if (-not $inst.modo_prueba) {
        if (Get-ScheduledTask -TaskPath "\$($inst.carpeta_tareas)\" -ErrorAction SilentlyContinue) {
            $null = Invoke-Programa "powershell.exe" @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "$Destino\tareas\windows\registrar_tareas.ps1", "-Carpeta", $inst.carpeta_tareas, "-Quitar") "No se pudieron quitar las tareas"
        }
        $servicio = Get-CimInstance Win32_Service -Filter "Name = '$($inst.servicio)'"
        if ($servicio -and $servicio.PathName.IndexOf("$Destino\mysql\my.ini", [StringComparison]::OrdinalIgnoreCase) -ge 0) {
            $null = Invoke-Programa "$env:SystemRoot\System32\sc.exe" @("delete", $inst.servicio) "No se pudo quitar el servicio"
        }
        $acceso = Get-AccesoDirecto $inst
        if (Test-Path -LiteralPath $acceso) { Remove-Item -LiteralPath $acceso }
    }

    Write-Paso "Quitar el programa"
    $script:Registro = $null
    $quitar = @(".venv", "app", "migrations", "sql", "tareas", "docs", "alembic.ini", "wsgi.py", ".flaskenv", ".env.example", "requirements.lock", "VERSION", "LICENSE", "README.md", "CHANGELOG.md", "SECURITY.md")
    if ($BorrarDatos) { $quitar += "mysql", "instance", $Marca }
    foreach ($nombre in $quitar + "instalador") {
        $ruta = Join-Path $Destino $nombre
        if (Test-Path -LiteralPath $ruta) { Remove-Item -LiteralPath $ruta -Recurse -Force }
    }
    if ($BorrarDatos) {
        Set-Location "$env:SystemDrive\"
        if (-not (Get-ChildItem -LiteralPath $Destino -Force)) { Remove-Item -LiteralPath $Destino }
        Write-Detalle "Se quitó el sistema con todos sus datos." "Green"
    } else {
        $inst.dependencias = ""
        Save-Instalacion $Destino $inst
        Write-Detalle "Se quitó el programa. Tus datos y respaldos siguen en $Destino" "Green"
        Write-Detalle "Para recuperarlo, volvé a ejecutar el instalador con la misma carpeta."
    }
    exit 0
} catch {
    Write-Host ""
    Write-Host "No se pudo terminar: $($_.Exception.Message)" -ForegroundColor Red
    Write-Registro "ERROR: $($_.Exception.Message)"
    exit 1
}
