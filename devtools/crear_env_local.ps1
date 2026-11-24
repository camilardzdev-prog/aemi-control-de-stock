<#
SOLO DESARROLLO (no se entrega).
Crea instance\.env a partir de .env.example con secretos aleatorios.
- No imprime ningun secreto.
- No sobrescribe un instance\.env existente.
- Deja el archivo legible/editable solo por el usuario actual.
Uso:  powershell -ExecutionPolicy Bypass -File devtools\crear_env_local.ps1
#>
$ErrorActionPreference = 'Stop'

$raiz = Split-Path -Parent $PSScriptRoot
$instance = Join-Path $raiz 'instance'
$destino = Join-Path $instance '.env'

if (Test-Path $destino) {
    Write-Host 'Ya existe instance\.env: no se modifica. Borralo primero si queres regenerarlo.' -ForegroundColor Yellow
    exit 1
}

function New-Secreto([int]$Bytes) {
    $buffer = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($buffer)
    $rng.Dispose()
    # Base64 url-safe: solo letras, digitos, '-' y '_' (sin comillas ni barras).
    return ([Convert]::ToBase64String($buffer)).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

$valores = @{
    'APP_ENV'               = 'development'
    'SECRET_KEY'            = (New-Secreto 48)
    'DB_HOST'               = '127.0.0.1'
    'DB_PORT'               = '3306'
    'DB_NAME'               = 'aemicode_stock'
    'DB_APP_PASSWORD'       = (New-Secreto 24)
    'DB_MIGRATOR_PASSWORD'  = (New-Secreto 24)
    'DB_BACKUP_PASSWORD'    = (New-Secreto 24)
    # Desarrollo local por http://127.0.0.1 (en produccion debe quedar en 1 con HTTPS).
    'SESSION_COOKIE_SECURE' = '0'
}

$lineas = New-Object System.Collections.Generic.List[string]
foreach ($linea in (Get-Content (Join-Path $raiz '.env.example') -Encoding UTF8)) {
    if ($linea -match '^([A-Z_]+)=' -and $valores.ContainsKey($Matches[1])) {
        $lineas.Add("$($Matches[1])=$($valores[$Matches[1]])")
    } else {
        $lineas.Add($linea)
    }
}
$lineas.Add('')
$lineas.Add('# ---- SOLO DESARROLLO: cuenta aislada para tests/mysql (bases aemicode_stock_test_%) ----')
$lineas.Add('STOCK_TEST_DB_USER=stock_test')
$lineas.Add("STOCK_TEST_DB_PASSWORD=$(New-Secreto 24)")
$lineas.Add('STOCK_TEST_DB_HOST=127.0.0.1')
$lineas.Add('STOCK_TEST_DB_PORT=3306')

New-Item -ItemType Directory -Force $instance | Out-Null
[System.IO.File]::WriteAllLines($destino, $lineas, (New-Object System.Text.UTF8Encoding $false))

# Solo el usuario actual puede leer/modificar el archivo.
$cuenta = "$env:USERDOMAIN\$env:USERNAME"
& icacls $destino /inheritance:r /grant:r "${cuenta}:(M)" | Out-Null

Write-Host 'Creado instance\.env con secretos aleatorios (no se muestran).' -ForegroundColor Green
Write-Host 'Siguiente paso: devtools\crear_usuarios_mysql.ps1'
