<#
Funciones que comparten instalar.ps1 y desinstalar.ps1. No se ejecuta solo.
#>
$ErrorActionPreference = "Stop"
$Utf8 = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = $Utf8
$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = $Utf8 } catch { Write-Verbose "sin consola" }

$Producto = "Aemi Control de Stock"
$Marca = "instalacion.json"
$Administradores = "*S-1-5-32-544"
$Sistema = "*S-1-5-18"
$Cuenta = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }
$script:Registro = $null

# La configuración sale solo de instance\.env de ESTA instalación. Una variable heredada
# (DB_NAME, DB_PORT...) tiene prioridad sobre ese archivo y apuntaría a otra base.
Get-ChildItem Env: | Where-Object {
    $_.Name -match '^(DB_|APP_|STOCK_|MAIL_|SESSION_|LOGIN_|RATELIMIT_|TRUSTED_PROXY|MAX_UPLOAD|FLASK_|PYTHONPATH$|PYTHONHOME$|SECRET_KEY$|DEBUG$|LOG_LEVEL$|MYSQLDUMP_PATH$)'
} | ForEach-Object { Remove-Item "Env:$($_.Name)" }

function Write-Registro([string]$Texto) {
    if ($script:Registro) {
        [System.IO.File]::AppendAllText($script:Registro, "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $Texto`r`n", $Utf8)
    }
}

function Write-Paso([string]$Texto) {
    Write-Host ""
    Write-Host "> $Texto" -ForegroundColor Cyan
    Write-Registro $Texto
}

function Write-Detalle([string]$Texto, [string]$Color = "Gray") {
    Write-Host "  $Texto" -ForegroundColor $Color
    Write-Registro "  $Texto"
}

function Test-Administrador {
    $yo = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    return $yo.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Start-ComoAdministrador([string]$Guion, [hashtable]$Parametros) {
    $lista = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$Guion`"")
    foreach ($p in $Parametros.GetEnumerator()) {
        if ($p.Value -is [switch]) { if ($p.Value) { $lista += "-$($p.Key)" } }
        else { $lista += "-$($p.Key)", "`"$($p.Value)`"" }
    }
    try { $proceso = Start-Process powershell.exe -Verb RunAs -ArgumentList $lista -PassThru -Wait }
    catch { Write-Host "Hace falta aceptar el permiso de administrador. No se cambió nada." -ForegroundColor Yellow; exit 1 }
    exit $proceso.ExitCode
}

# Ejecuta un programa y guarda su salida en el registro. Nunca pasar contraseñas como argumento.
function Invoke-Programa([string]$Exe, [string[]]$Argumentos, [string]$Error_, [string]$Entrada) {
    $anterior = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($Entrada) { $salida = $Entrada | & $Exe @Argumentos 2>&1 | ForEach-Object { "$_" } }
        else { $salida = & $Exe @Argumentos 2>&1 | ForEach-Object { "$_" } }
        $codigo = $LASTEXITCODE
    } finally { $ErrorActionPreference = $anterior }
    foreach ($linea in $salida) { if ($linea.Trim()) { Write-Registro "    $linea" } }
    if ($codigo -ne 0 -and $Error_) { throw "$Error_ (código $codigo)" }
    return , @($salida)
}

function Set-Acceso([string]$Ruta, [string[]]$Permisos) {
    # Quita lo heredado y deja solo los permisos indicados.
    $argumentos = @($Ruta, "/inheritance:r")
    foreach ($p in $Permisos) { $argumentos += "/grant:r", $p }
    $null = Invoke-Programa "$env:SystemRoot\System32\icacls.exe" $argumentos "No se pudieron ajustar los permisos de $Ruta"
}

function Read-Instalacion([string]$Destino) {
    $archivo = Join-Path $Destino $Marca
    if (-not (Test-Path -LiteralPath $archivo)) { return $null }
    $datos = Get-Content -LiteralPath $archivo -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($datos.producto -ne $Producto) { throw "$archivo no corresponde a $Producto." }
    return $datos
}

function Save-Instalacion([string]$Destino, $Datos) {
    [System.IO.File]::WriteAllText((Join-Path $Destino $Marca), ($Datos | ConvertTo-Json), $Utf8)
}

function Test-Puerto([int]$Puerto) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $Puerto -ErrorAction SilentlyContinue)
}

function Wait-Condicion([scriptblock]$Condicion, [int]$Segundos, [string]$Error_) {
    $limite = (Get-Date).AddSeconds($Segundos)
    while ((Get-Date) -lt $limite) {
        if (& $Condicion) { return }
        Start-Sleep -Milliseconds 300
    }
    throw $Error_
}

# ------------------------------------------------------------------ MySQL propio
function Test-MySQL([string]$Destino, $Inst) {
    # Sin registro: mientras arranca, los intentos fallidos son esperables.
    if (-not (Test-Puerto $Inst.puerto_mysql)) { return $false }
    $anterior = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { $salida = & (Join-Path $Inst.mysql_bin "mysqladmin.exe") "--defaults-file=$Destino\mysql\admin.cnf" "--connect-timeout=2" "ping" 2>&1 | ForEach-Object { "$_" } }
    finally { $ErrorActionPreference = $anterior }
    return ($salida -join " ") -match "is alive"
}

function Test-DatosLibres([string]$Destino) {
    # MySQL cierra el puerto antes de soltar sus archivos: arrancarlo de nuevo ahí falla.
    try {
        [System.IO.File]::Open("$Destino\mysql\datos\ibdata1", "Open", "ReadWrite", "None").Dispose()
        return $true
    } catch { return $false }
}

function Close-MySQL([string]$Destino, $Inst) {
    $null = Invoke-Programa (Join-Path $Inst.mysql_bin "mysqladmin.exe") @(
        "--defaults-file=$Destino\mysql\admin.cnf", "shutdown") "No se pudo detener la base de datos"
    Wait-Condicion { -not (Test-Puerto $Inst.puerto_mysql) -and (Test-DatosLibres $Destino) } 60 "La base de datos no se detuvo."
}

function Start-MySQL([string]$Destino, $Inst) {
    if ($Inst.modo_prueba) {
        if (-not (Test-Puerto $Inst.puerto_mysql)) {
            Start-Process (Join-Path $Inst.mysql_bin "mysqld.exe") -ArgumentList "--defaults-file=`"$Destino\mysql\my.ini`"" -WindowStyle Hidden
        }
    } elseif ((Get-Service $Inst.servicio).Status -ne "Running") { Start-Service $Inst.servicio }
    Wait-Condicion { Test-MySQL $Destino $Inst } 60 "La base de datos no arrancó. El detalle está en $Destino\mysql\mysql.log"
}

function Stop-MySQL([string]$Destino, $Inst) {
    if (-not $Inst.modo_prueba) {
        $servicio = Get-Service $Inst.servicio -ErrorAction SilentlyContinue
        if ($servicio -and $servicio.Status -ne "Stopped") {
            Stop-Service $Inst.servicio
            $servicio.WaitForStatus("Stopped", [TimeSpan]::FromSeconds(60))
        }
    } elseif (Test-Puerto $Inst.puerto_mysql) { Close-MySQL $Destino $Inst }
}

function Invoke-Sql([string]$Destino, $Inst, [string]$Sql, [string]$Error_) {
    # El SQL va por la entrada estándar: puede tener contraseñas.
    return Invoke-Programa (Join-Path $Inst.mysql_bin "mysql.exe") @(
        "--defaults-file=$Destino\mysql\admin.cnf", "--batch", "--skip-column-names") $Error_ $Sql
}

# ------------------------------------------------------------------ servidor web
function Get-ProcesosServidor([string]$Destino) {
    $python = Join-Path $Destino ".venv\Scripts\python.exe"
    return @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object {
        $_.CommandLine -and $_.CommandLine.IndexOf($python, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and
        $_.CommandLine -match 'wsgi\.py'
    })
}

function Stop-Servidor([string]$Destino, $Inst) {
    if (-not $Inst.modo_prueba) {
        Get-ScheduledTask -TaskPath "\$($Inst.carpeta_tareas)\" -TaskName servidor -ErrorAction SilentlyContinue | Stop-ScheduledTask
    }
    # Detener la tarea no siempre cierra el proceso de Python que abrió.
    foreach ($p in Get-ProcesosServidor $Destino) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    Wait-Condicion { -not (Get-ProcesosServidor $Destino) } 20 "El sistema no se detuvo."
}

function Get-AccesoDirecto($Inst) {
    if ($Inst.modo_prueba) { return $null }
    return Join-Path ([Environment]::GetFolderPath("CommonDesktopDirectory")) "$($Inst.acceso).url"
}
