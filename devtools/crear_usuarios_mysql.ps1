<#
SOLO DESARROLLO (no se entrega).
Ejecuta las plantillas SQL de usuarios/permisos con una cuenta administradora de MySQL,
tomando nombres y contraseñas de instance\.env. La contraseña del administrador la pide
el cliente mysql en la consola: este script nunca la ve.

El SQL completado (con contraseñas) se escribe en un archivo temporal con permisos solo
para el usuario actual y se BORRA siempre al terminar, aunque haya errores.

Pasos:
  -Paso usuarios    (antes de migrar) sql\grants.sql.template + devtools\cuenta_tests.sql.template
                    + sincroniza contraseñas con instance\.env + habilita triggers con binlog activo.
  -Paso grants_app  (despues de `flask stock migrar`) sql\grants_app.sql.template
                    Es seguro repetirlo. Al terminar corre `flask stock verificar`.

Uso:
  powershell -ExecutionPolicy Bypass -File devtools\crear_usuarios_mysql.ps1 -Paso usuarios
  powershell -ExecutionPolicy Bypass -File devtools\crear_usuarios_mysql.ps1 -Paso grants_app
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet('usuarios', 'grants_app')][string]$Paso,
    [string]$AdminUser = 'root',
    [string]$MysqlBin = 'C:\Program Files\MySQL\MySQL Server 8.4\bin\mysql.exe',
    [string]$Flask
)
$ErrorActionPreference = 'Stop'

$raiz = Split-Path -Parent $PSScriptRoot
if (-not $Flask) { $Flask = Join-Path $raiz '.venv\Scripts\flask.exe' }
$envFile = Join-Path $raiz 'instance\.env'
if (-not (Test-Path $envFile)) { throw 'No existe instance\.env (ejecuta primero devtools\crear_env_local.ps1).' }
if (-not (Test-Path $MysqlBin)) { throw "No se encontro mysql.exe en $MysqlBin" }

$cfg = @{}
foreach ($linea in (Get-Content $envFile -Encoding UTF8)) {
    if ($linea -match '^\s*([A-Z_]+)=(.*)$') { $cfg[$Matches[1]] = $Matches[2].Trim() }
}

function Get-Requerido([string]$Clave) {
    if (-not $cfg[$Clave]) { throw "Falta $Clave en instance\.env" }
    if ($cfg[$Clave] -match "['\\`"]") { throw "$Clave contiene comillas o barras invertidas: regenerala." }
    return $cfg[$Clave]
}

$dbHost = Get-Requerido 'DB_HOST'
$dbPort = Get-Requerido 'DB_PORT'
$dbName = Get-Requerido 'DB_NAME'
if ($dbName -notmatch '^[A-Za-z0-9_]+$') { throw 'DB_NAME solo puede tener letras, digitos y _' }

# Las plantillas usan los nombres de usuario estandar.
foreach ($par in @(@('DB_APP_USER', 'stock_app'), @('DB_MIGRATOR_USER', 'stock_migrator'), @('DB_BACKUP_USER', 'stock_backup'))) {
    if ((Get-Requerido $par[0]) -ne $par[1]) { throw "$($par[0]) debe ser $($par[1]) para usar las plantillas." }
}

function Expand-Plantilla([string]$Ruta) {
    $texto = [System.IO.File]::ReadAllText((Join-Path $raiz $Ruta), [System.Text.Encoding]::UTF8)
    return $texto.Replace('__DB_NAME__', $dbName).Replace('__APP_HOST__', $dbHost)
}

if ($Paso -eq 'usuarios') {
    $appPwd = Get-Requerido 'DB_APP_PASSWORD'
    $migPwd = Get-Requerido 'DB_MIGRATOR_PASSWORD'
    $bkpPwd = Get-Requerido 'DB_BACKUP_PASSWORD'
    $testPwd = Get-Requerido 'STOCK_TEST_DB_PASSWORD'
    if ((Get-Requerido 'STOCK_TEST_DB_USER') -ne 'stock_test') { throw 'STOCK_TEST_DB_USER debe ser stock_test.' }

    $sql = Expand-Plantilla 'sql\grants.sql.template'
    $sql = $sql.Replace('__APP_PASSWORD__', $appPwd)
    $sql = $sql.Replace('__MIGRATOR_PASSWORD__', $migPwd)
    $sql = $sql.Replace('__BACKUP_PASSWORD__', $bkpPwd)
    $sql += "`n" + (Expand-Plantilla 'devtools\cuenta_tests.sql.template').Replace('__TEST_PASSWORD__', $testPwd)
    # Si los usuarios ya existian, CREATE USER IF NOT EXISTS no cambia la clave: se sincroniza.
    $sql += @"

ALTER USER 'stock_app'@'$dbHost' IDENTIFIED BY '$appPwd';
ALTER USER 'stock_migrator'@'$dbHost' IDENTIFIED BY '$migPwd';
ALTER USER 'stock_backup'@'$dbHost' IDENTIFIED BY '$bkpPwd';
ALTER USER 'stock_test'@'127.0.0.1' IDENTIFIED BY '$testPwd';
-- MySQL 8.4 tiene binlog activo: sin esto, cuentas sin SUPER no pueden crear triggers.
SET PERSIST log_bin_trust_function_creators = 1;
"@
} else {
    $sql = Expand-Plantilla 'sql\grants_app.sql.template'
}

$tmp = Join-Path $env:TEMP ('aemicode_' + [guid]::NewGuid().ToString('N') + '.sql')
try {
    [System.IO.File]::WriteAllText($tmp, $sql, (New-Object System.Text.UTF8Encoding $false))
    & icacls $tmp /inheritance:r /grant:r "$env:USERDOMAIN\${env:USERNAME}:(M)" | Out-Null

    Write-Host "Paso '$Paso' en MySQL $dbHost`:$dbPort. Se va a pedir la contrasena de '$AdminUser'." -ForegroundColor Cyan
    $comando = "`"$MysqlBin`" --host=$dbHost --port=$dbPort --user=$AdminUser --password --default-character-set=utf8mb4 < `"$tmp`""
    & cmd.exe /c $comando
    if ($LASTEXITCODE -ne 0) { throw "mysql termino con codigo $LASTEXITCODE (no se aplico el paso completo)." }
    Write-Host "Paso '$Paso' aplicado correctamente." -ForegroundColor Green
}
finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
    if (Test-Path $tmp) { Write-Host "ATENCION: no se pudo borrar $tmp; borralo a mano." -ForegroundColor Red }
}

if ($Paso -eq 'grants_app') {
    Write-Host 'Verificando la instalacion...' -ForegroundColor Cyan
    Push-Location $raiz
    try { & $Flask stock verificar } finally { Pop-Location }
    exit $LASTEXITCODE
}
