<#
.SYNOPSIS
  Instala Aemi Control de Stock en Windows, o completa y actualiza una instalación hecha con él.

.DESCRIPTION
  Se abre con doble clic en Instalar.cmd. Guía completa: docs\INSTALADOR.md

  - Instala, si faltan, Python 3.12 y MySQL 8.4 con winget, que los baja del sitio de cada editor y
    comprueba su SHA-256. Este paquete no los incluye.
  - Crea un MySQL propio: otra carpeta, otro puerto y otro servicio. No usa ni modifica otro MySQL.
  - Genera las claves al azar. No las muestra ni las escribe en el registro.
  - Se puede repetir: conserva claves, datos y respaldos, y continúa desde donde quedó.

.PARAMETER ModoPrueba
  Solo desarrollo: no pide permisos de administrador ni crea servicio, tareas o acceso directo.
#>
[CmdletBinding()]
param(
    [string]$Destino = "C:\AemiStock",
    [string]$Servicio = "AemiStockMySQL",
    [string]$CarpetaTareas = "AemiStock",
    [string]$Acceso = "Aemi Control de Stock",
    [int]$PuertoWeb = 8000,
    [int]$PuertoMySQL = 3316,
    [string]$MysqlBin,
    [switch]$ModoPrueba
)

. (Join-Path $PSScriptRoot "comun.ps1")
$Origen = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Base = "aemicode_stock"
$HostDb = "127.0.0.1"

if (-not $ModoPrueba -and -not (Test-Administrador)) { Start-ComoAdministrador $PSCommandPath $PSBoundParameters }

function New-Clave([int]$Bytes) {
    $buffer = New-Object byte[] $Bytes
    $azar = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $azar.GetBytes($buffer)
    $azar.Dispose()
    return [Convert]::ToBase64String($buffer).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Confirm-Destino([string]$Ruta) {
    if ($Ruta -notmatch '^[A-Za-z]:\\[A-Za-z0-9 _.\\-]+$') {
        throw "La carpeta de instalación tiene que ser una ruta local sin tildes ni símbolos, por ejemplo C:\AemiStock."
    }
    $completa = [System.IO.Path]::GetFullPath($Ruta).TrimEnd('\')
    $prohibidas = @($env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramData, $env:USERPROFILE) | Where-Object { $_ }
    foreach ($p in $prohibidas) {
        if ($completa -eq $p.TrimEnd('\') -or $completa -like "$env:SystemRoot\*") { throw "No se puede instalar en $completa." }
    }
    if ($completa -ne $Origen -and ("$completa\" -like "$Origen\*" -or "$Origen\" -like "$completa\*")) {
        throw "La carpeta de instalación no puede estar dentro del paquete descomprimido, ni al revés."
    }
    if ((Test-Path -LiteralPath $completa) -and -not (Test-Path -LiteralPath (Join-Path $completa $Marca)) -and
        (Get-ChildItem -LiteralPath $completa -Force | Select-Object -First 1)) {
        throw "$completa ya existe, tiene archivos y no la creó este instalador. No se cambió nada."
    }
    return $completa
}

function Get-PuertoLibre([int]$Inicial) {
    foreach ($p in $Inicial..($Inicial + 50)) { if (-not (Test-Puerto $p)) { return $p } }
    throw "No hay un puerto libre desde el $Inicial."
}

# ------------------------------------------------------------------ requisitos
function Find-Python {
    foreach ($raiz in "HKLM:", "HKCU:") {
        $clave = Get-ItemProperty "$raiz\SOFTWARE\Python\PythonCore\3.12\InstallPath" -ErrorAction SilentlyContinue
        if ($clave) {
            $exe = Join-Path $clave.'(default)' "python.exe"
            if (Test-Path -LiteralPath $exe) { return $exe }
        }
    }
}

function Find-MySQL {
    foreach ($carpeta in @($MysqlBin, "$env:ProgramFiles\MySQL\MySQL Server 8.4\bin") | Where-Object { $_ }) {
        if (Test-Path -LiteralPath (Join-Path $carpeta "mysqld.exe")) { return $carpeta }
    }
}

function Test-VisualC {
    $clave = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" -ErrorAction SilentlyContinue
    return $clave -and $clave.Installed -eq 1
}

function Get-VersionMySQL {
    $salida = Invoke-Programa "winget.exe" @("show", "--id", "Oracle.MySQL", "--exact", "--source", "winget", "--versions", "--accept-source-agreements", "--disable-interactivity") "No se pudo consultar la versión de MySQL"
    $version = $salida | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^8\.4\.\d+$' } | Sort-Object { [version]$_ } -Descending | Select-Object -First 1
    if (-not $version) { throw "winget no ofrece MySQL 8.4." }
    return $version
}

function Install-Requisitos {
    $faltan = @()
    if (-not (Test-VisualC)) { $faltan += , @("Microsoft Visual C++", "Microsoft.VCRedist.2015+.x64", @()) }
    if (-not (Find-Python)) { $faltan += , @("Python 3.12", "Python.Python.3.12", @("--scope", "machine")) }
    if (-not (Find-MySQL)) { $faltan += , @("MySQL 8.4", "Oracle.MySQL", $null) }
    if (-not $faltan) { Write-Detalle "Python 3.12, MySQL 8.4 y Visual C++ ya están instalados." "Green"; return }

    $nombres = ($faltan | ForEach-Object { $_[0] }) -join ", "
    if ($ModoPrueba) { throw "Falta: $nombres. El modo de prueba no instala programas." }
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw "Falta el instalador de aplicaciones de Windows (winget). Abrí Microsoft Store, buscá «Instalador de aplicación», actualizalo y volvé a empezar."
    }
    Write-Detalle "Falta instalar: $nombres"
    Write-Detalle "Se bajan del sitio oficial de cada uno. Tienen licencia propia:"
    Write-Detalle "Python: docs.python.org/3/license.html · MySQL Community: www.mysql.com/about/legal"
    if ((Read-Host "  ¿Aceptás esas licencias y los instalamos? (S/N)") -notmatch '^\s*[sS]') { throw "No se instalaron. No se cambió nada más." }
    foreach ($f in $faltan) {
        Write-Detalle "Instalando $($f[0]). Puede tardar varios minutos..."
        $extra = if ($null -eq $f[2]) { @("--version", (Get-VersionMySQL)) } else { $f[2] }
        # winget compara el SHA-256 del archivo bajado con el publicado y no instala si difiere.
        $null = Invoke-Programa "winget.exe" (@("install", "--id", $f[1], "--exact", "--source", "winget", "--silent", "--disable-interactivity", "--accept-package-agreements", "--accept-source-agreements") + $extra)
    }
    if (-not (Test-VisualC) -or -not (Find-Python) -or -not (Find-MySQL)) {
        throw "Alguno de los programas no quedó instalado. Reiniciá Windows y volvé a ejecutar el instalador."
    }
}

function Test-Equipo {
    if (-not [Environment]::Is64BitOperatingSystem) { throw "Se necesita Windows de 64 bits." }
    if ([Environment]::OSVersion.Version.Build -lt 17763) { throw "Se necesita Windows 10 versión 1809 o posterior." }
    $libre = (Get-PSDrive $Destino.Substring(0, 1)).Free / 1GB
    if ($libre -lt 5) { throw "Hacen falta 5 GB libres en el disco $($Destino.Substring(0, 1)):. Hay $([math]::Round($libre, 1))." }
    $memoria = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB
    if ($memoria -lt 3.5) { Write-Detalle "El equipo tiene poca memoria ($([math]::Round($memoria, 1)) GB). Puede funcionar lento." "Yellow" }
    Write-Detalle "Windows, disco y memoria: correctos." "Green"
}

# ------------------------------------------------------------------ pasos
function Copy-Programa {
    if ($Origen -eq $Destino) { return }
    foreach ($carpeta in "app", "migrations", "sql", "tareas", "docs", "instalador") {
        # /MIR alcanza solo a carpetas del programa: los datos están en instance y mysql.
        $null = Invoke-Programa "$env:SystemRoot\System32\robocopy.exe" @("$Origen\$carpeta", "$Destino\$carpeta", "/MIR", "/XD", "__pycache__", "/R:2", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")
        if ($LASTEXITCODE -ge 8) { throw "No se pudo copiar $carpeta." }
    }
    foreach ($archivo in "alembic.ini", "wsgi.py", ".flaskenv", ".env.example", "requirements.lock", "VERSION", "LICENSE", "README.md", "CHANGELOG.md", "SECURITY.md") {
        Copy-Item -LiteralPath (Join-Path $Origen $archivo) -Destination $Destino -Force
    }
}

function Install-Dependencias($Inst) {
    $lock = (Get-FileHash (Join-Path $Destino "requirements.lock") -Algorithm SHA256).Hash
    $python = Join-Path $Destino ".venv\Scripts\python.exe"
    if ($Inst.dependencias -eq $lock -and (Test-Path -LiteralPath $python)) { Write-Detalle "Ya estaban instalados." "Green"; return }
    $Inst.dependencias = ""
    Save-Instalacion $Destino $Inst
    $null = Invoke-Programa (Find-Python) @("-m", "venv", "--clear", (Join-Path $Destino ".venv")) "No se pudo preparar Python"
    # Con --require-hashes, pip rechaza cualquier archivo distinto del probado.
    $null = Invoke-Programa $python @("-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--only-binary", ":all:", "--require-hashes", "-r", (Join-Path $Destino "requirements.lock")) "No se pudieron bajar los componentes. Revisá la conexión a Internet"
    $Inst.dependencias = $lock
    Save-Instalacion $Destino $Inst
}

function New-Configuracion($Inst) {
    $archivo = Join-Path $Destino "instance\.env"
    if (Test-Path -LiteralPath $archivo) { Write-Detalle "Se conserva la configuración existente." "Green"; return }
    $valores = @{
        SECRET_KEY = New-Clave 48; DB_HOST = $HostDb; DB_PORT = $Inst.puerto_mysql; DB_NAME = $Base
        DB_APP_PASSWORD = New-Clave 24; DB_MIGRATOR_PASSWORD = New-Clave 24; DB_BACKUP_PASSWORD = New-Clave 24
        STOCK_PORT = $Inst.puerto_web
    }
    $lineas = foreach ($linea in Get-Content (Join-Path $Destino ".env.example") -Encoding UTF8) {
        if ($linea -match '^([A-Z_]+)=' -and $valores.ContainsKey($Matches[1])) { "$($Matches[1])=$($valores[$Matches[1]])" } else { $linea }
    }
    $lineas += "MYSQLDUMP_PATH=$(Join-Path $Inst.mysql_bin 'mysqldump.exe')"
    [System.IO.File]::WriteAllLines($archivo, [string[]]$lineas, $Utf8)
}

function Get-Configuracion {
    $cfg = @{}
    foreach ($linea in Get-Content (Join-Path $Destino "instance\.env") -Encoding UTF8) {
        if ($linea -match '^([A-Z_]+)=(.*)$') { $cfg[$Matches[1]] = $Matches[2].Trim() }
    }
    return $cfg
}

function Initialize-MySQL($Inst) {
    $mysql = Join-Path $Destino "mysql"
    $datos = Join-Path $mysql "datos"
    $mysqld = Join-Path $Inst.mysql_bin "mysqld.exe"
    if (-not $Inst.base_lista) {
        if (Test-Path -LiteralPath $datos) {
            # Quedó de un intento interrumpido, antes de guardar datos. No se borra: se aparta.
            Rename-Item -LiteralPath $datos "datos-incompletos-$(Get-Date -Format yyyyMMdd-HHmmss)"
        }
        $barras = { param($r) $r.Replace('\', '/') }
        [System.IO.File]::WriteAllText("$mysql\my.ini", @"
[mysqld]
basedir="$(& $barras (Split-Path $Inst.mysql_bin))"
datadir="$(& $barras $datos)"
log-error="$(& $barras "$mysql\mysql.log")"
port=$($Inst.puerto_mysql)
bind-address=127.0.0.1
mysqlx=OFF
character-set-server=utf8mb4
collation-server=utf8mb4_0900_ai_ci
# Un solo equipo, con respaldo diario completo: sin registro binario, que ocuparía disco.
disable-log-bin
"@, $Utf8)
        $clave = New-Clave 24
        [System.IO.File]::WriteAllText("$mysql\admin.cnf", "[client]`r`nuser=root`r`npassword=$clave`r`nhost=$HostDb`r`nport=$($Inst.puerto_mysql)`r`ndefault-character-set=utf8mb4`r`n", $Utf8)
        $null = Invoke-Programa $mysqld @("--defaults-file=$mysql\my.ini", "--initialize-insecure") "No se pudo crear la base de datos"
        # La clave se pone con --init-file, que corre antes de aceptar conexiones: root nunca queda sin clave.
        $inicial = "$mysql\inicial.sql"
        try {
            [System.IO.File]::WriteAllText($inicial, "ALTER USER 'root'@'localhost' IDENTIFIED BY '$clave';`n", $Utf8)
            Start-Process $mysqld -ArgumentList "--defaults-file=`"$mysql\my.ini`"", "--init-file=`"$(& $barras $inicial)`"" -WindowStyle Hidden
            Wait-Condicion { Test-MySQL $Destino $Inst } 60 "La base de datos no arrancó. El detalle está en $mysql\mysql.log"
        } finally { Remove-Item -LiteralPath $inicial -Force -ErrorAction SilentlyContinue }
        Close-MySQL $Destino $Inst
        $Inst.base_lista = $true
        Save-Instalacion $Destino $Inst
    }
    if (-not $ModoPrueba) { Register-ServicioMySQL $Inst }
    Start-MySQL $Destino $Inst
}

function Register-ServicioMySQL($Inst) {
    $mysql = Join-Path $Destino "mysql"
    $existente = Get-CimInstance Win32_Service -Filter "Name = '$($Inst.servicio)'"
    if ($existente) {
        if ($existente.PathName.IndexOf("$mysql\my.ini", [StringComparison]::OrdinalIgnoreCase) -lt 0) { throw "Ya existe un servicio $($Inst.servicio) de otra instalación. No se modificó." }
        return
    }
    $null = Invoke-Programa (Join-Path $Inst.mysql_bin "mysqld.exe") @("--install", $Inst.servicio, "--defaults-file=$mysql\my.ini") "No se pudo crear el servicio de la base"
    # Cuenta propia del servicio, sin contraseña y sin permisos de administrador.
    $null = Invoke-Programa "$env:SystemRoot\System32\sc.exe" @("config", $Inst.servicio, "obj=", "NT SERVICE\$($Inst.servicio)") "No se pudo ajustar la cuenta del servicio"
    $null = Invoke-Programa "$env:SystemRoot\System32\icacls.exe" @($mysql, "/grant", "NT SERVICE\$($Inst.servicio):(OI)(CI)M", "/T", "/Q") "No se pudieron ajustar los permisos de la base"
    Set-Acceso "$mysql\admin.cnf" @("${Administradores}:F", "${Sistema}:F")
}

function Set-CuentasMySQL($Inst) {
    $cfg = Get-Configuracion
    $sql = [System.IO.File]::ReadAllText((Join-Path $Destino "sql\grants.sql.template"), $Utf8)
    $sql = $sql.Replace('__DB_NAME__', $Base).Replace('__APP_HOST__', $HostDb).Replace('__APP_PASSWORD__', $cfg.DB_APP_PASSWORD)
    $sql = $sql.Replace('__MIGRATOR_PASSWORD__', $cfg.DB_MIGRATOR_PASSWORD).Replace('__BACKUP_PASSWORD__', $cfg.DB_BACKUP_PASSWORD)
    $null = Invoke-Sql $Destino $Inst $sql "No se pudieron crear las cuentas de la base"
}

function Invoke-Stock([string[]]$Argumentos, [string]$Error_) {
    return Invoke-Programa (Join-Path $Destino ".venv\Scripts\flask.exe") (@("stock") + $Argumentos) $Error_
}

function Update-Esquema($Inst) {
    # Última barrera antes de escribir: la configuración tiene que apuntar a la base de esta carpeta.
    $config = (Invoke-Stock @("verificar-config") "La configuración no es válida") -join "`n"
    if (-not $config.Contains("${HostDb}:$($Inst.puerto_mysql)/$Base")) { throw "La configuración apunta a otra base. No se modificó." }
    $null = Invoke-Stock @("migrar") "No se pudo preparar la base"
    $sql = [System.IO.File]::ReadAllText((Join-Path $Destino "sql\grants_app.sql.template"), $Utf8)
    $null = Invoke-Sql $Destino $Inst $sql.Replace('__DB_NAME__', $Base).Replace('__APP_HOST__', $HostDb) "No se pudieron dar los permisos"
}

function New-PrimeraCuenta($Inst) {
    $cantidad = (Invoke-Sql $Destino $Inst "SELECT COUNT(*) FROM $Base.usuarios;" "No se pudo consultar la base")[0]
    if ([int]$cantidad -gt 0) { Write-Detalle "Ya hay una cuenta creada. Se conserva." "Green"; return }
    if ($ModoPrueba) { Write-Detalle "Modo de prueba: la cuenta no se crea acá."; return }
    Write-Detalle "Te va a pedir los datos del negocio y de la persona administradora."
    Write-Detalle "Entre corchetes aparece el valor sugerido: con Enter lo aceptás."
    while ($true) {
        # Directo en la consola: la contraseña la pide y la guarda el sistema, no este instalador.
        & (Join-Path $Destino ".venv\Scripts\flask.exe") stock instalar --sin-migrar
        if ($LASTEXITCODE -eq 0) { Write-Registro "  Cuenta creada."; return }
        if ((Read-Host "  ¿Probamos de nuevo? (S/N)") -notmatch '^\s*[sS]') { throw "Falta crear la primera cuenta." }
    }
}

function Start-Sistema($Inst) {
    $ejecutar = Join-Path $Destino "tareas\windows\ejecutar.ps1"
    if ($ModoPrueba) {
        Start-Process powershell.exe -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$ejecutar`"", "-Comando", "servidor" -WindowStyle Hidden
    } else {
        $null = Invoke-Programa "powershell.exe" @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "$Destino\tareas\windows\registrar_tareas.ps1", "-Carpeta", $Inst.carpeta_tareas, "-IncluirServidor") "No se pudieron programar las tareas"
        Start-ScheduledTask -TaskPath "\$($Inst.carpeta_tareas)\" -TaskName servidor
    }
    $url = "http://127.0.0.1:$($Inst.puerto_web)/login"
    Wait-Condicion {
        try { (Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { $false }
    } 60 "El sistema no respondió. El detalle está en $Destino\instance\logs\servidor.log"
    $acceso = Get-AccesoDirecto $Inst
    if ($acceso) { [System.IO.File]::WriteAllText($acceso, "[InternetShortcut]`r`nURL=http://127.0.0.1:$($Inst.puerto_web)/`r`n", $Utf8) }
}

# ------------------------------------------------------------------ recorrido
try {
    Write-Host ""
    Write-Host "Instalación de $Producto" -ForegroundColor White
    $Destino = Confirm-Destino $Destino
    $versionNueva = (Get-Content (Join-Path $Origen "VERSION") -Raw).Trim()
    if ((Get-Content (Join-Path $Origen "LICENSE") -Encoding UTF8) -notcontains "Tipo de licencia: comercial") {
        Write-Detalle "Esta copia tiene licencia de evaluación: usala solo con datos de prueba." "Yellow"
    }

    Write-Paso "1 de 8 · Comprobar el equipo"
    Test-Equipo
    $inst = Read-Instalacion $Destino
    if ($inst) {
        if ([bool]$inst.modo_prueba -ne [bool]$ModoPrueba) { throw "Esta carpeta se instaló de otro modo. No se cambió nada." }
        if ([version]$inst.version -gt [version]$versionNueva) { throw "Ya está instalada la versión $($inst.version), más nueva que esta ($versionNueva). No se cambió nada." }
        Write-Detalle "Hay una instalación en $Destino. Se conservan sus datos." "Green"
    }
    Install-Requisitos

    if (-not $inst) {
        $web = Get-PuertoLibre $PuertoWeb
        $inst = [pscustomobject]@{
            producto = $Producto; version = $versionNueva; servicio = $Servicio; carpeta_tareas = $CarpetaTareas
            acceso = $Acceso; puerto_web = $web; puerto_mysql = Get-PuertoLibre $PuertoMySQL
            mysql_bin = Find-MySQL; modo_prueba = [bool]$ModoPrueba; base_lista = $false; dependencias = ""; completa = $false
        }
        if (-not $ModoPrueba) {
            if (Get-Service $Servicio -ErrorAction SilentlyContinue) { throw "Ya existe un servicio $Servicio de otra instalación. No se cambió nada." }
            if (Get-ScheduledTask -TaskPath "\$CarpetaTareas\" -ErrorAction SilentlyContinue) { throw "Ya existen tareas programadas en $CarpetaTareas de otra instalación. No se cambió nada." }
        }
        New-Item -ItemType Directory -Force $Destino | Out-Null
        $permisos = if ($ModoPrueba) { @("${Cuenta}:(OI)(CI)F") } else { @("${Administradores}:(OI)(CI)F", "${Sistema}:(OI)(CI)F", "${Cuenta}:(OI)(CI)RX") }
        Set-Acceso $Destino $permisos
        Save-Instalacion $Destino $inst
    }
    foreach ($carpeta in "instance", "instance\logs", "instance\backups", "instance\uploads", "mysql") {
        New-Item -ItemType Directory -Force (Join-Path $Destino $carpeta) | Out-Null
    }
    if (-not $ModoPrueba) {
        Set-Acceso (Join-Path $Destino "instance") @("${Administradores}:(OI)(CI)F", "${Sistema}:(OI)(CI)F", "${Cuenta}:(OI)(CI)M")
        if (-not $inst.base_lista) { Set-Acceso (Join-Path $Destino "mysql") @("${Administradores}:(OI)(CI)F", "${Sistema}:(OI)(CI)F") }
    }
    $script:Registro = Join-Path $Destino "instance\logs\instalacion.log"
    Set-Location $Destino

    if ($inst.completa -and (Test-Path -LiteralPath (Join-Path $Destino ".venv\Scripts\flask.exe"))) {
        Write-Paso "Respaldar antes de cambiar"
        Start-MySQL $Destino $inst
        $null = Invoke-Stock @("backup") "No se pudo hacer el respaldo previo. No se cambió nada"
        Write-Detalle "Respaldo guardado en $Destino\instance\backups" "Green"
    }
    Stop-Servidor $Destino $inst

    Write-Paso "2 de 8 · Copiar el programa"
    Copy-Programa
    $inst.version = $versionNueva
    Save-Instalacion $Destino $inst

    Write-Paso "3 de 8 · Bajar los componentes (puede tardar unos minutos)"
    Install-Dependencias $inst

    Write-Paso "4 de 8 · Crear la configuración y las claves"
    New-Configuracion $inst

    Write-Paso "5 de 8 · Preparar la base de datos"
    Initialize-MySQL $inst
    Set-CuentasMySQL $inst
    Update-Esquema $inst

    Write-Paso "6 de 8 · Primera cuenta"
    New-PrimeraCuenta $inst

    Write-Paso "7 de 8 · Arranque automático, respaldo diario y acceso directo"
    Start-Sistema $inst

    Write-Paso "8 de 8 · Primer respaldo y control final"
    $null = Invoke-Stock @("backup") "No se pudo hacer el primer respaldo"
    if (-not $ModoPrueba) { $null = Invoke-Stock @("verificar") "El control final encontró un problema" }
    $inst.completa = $true
    Save-Instalacion $Destino $inst

    Write-Host ""
    Write-Detalle "Listo. Abrí el sistema con el acceso directo del escritorio o en:" "Green"
    Write-Detalle "http://127.0.0.1:$($inst.puerto_web)/" "White"
    Write-Detalle "Los respaldos quedan en $Destino\instance\backups. Guardá una copia fuera de este equipo."
    if (-not $ModoPrueba) { Start-Process "http://127.0.0.1:$($inst.puerto_web)/" }
    exit 0
} catch {
    Write-Host ""
    Write-Host "No se pudo terminar: $($_.Exception.Message)" -ForegroundColor Red
    Write-Registro "ERROR: $($_.Exception.Message)"
    if ($script:Registro) {
        Write-Host "Podés volver a ejecutar el instalador: continúa desde donde quedó y no borra datos."
        Write-Host "Detalle para quien te ayude (sin contraseñas): $script:Registro"
    }
    exit 1
}
