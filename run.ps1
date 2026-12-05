# Lanzador de Pegao (Windows). La primera vez crea .venv, luego abre la app y el navegador.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Test-Supported($exe) {
    # solo de 3.10 a 3.13: los Python mas nuevos aun no tienen paquetes de onnxruntime, y faster-whisper no se puede instalar
    try {
        & $exe -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)" 2>$null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
}

function Find-Python {
    foreach ($v in '3.12', '3.13', '3.11', '3.10') {
        try {
            $p = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $p) { return "$p".Trim() }
        } catch {}
    }
    if (Test-Supported 'python') { return 'python' }
    return $null
}

$venvPy = '.venv/Scripts/python.exe'
$ready = '.venv/installed.ok'
if ((Test-Path $venvPy) -and -not (Test-Supported $venvPy)) {
    Write-Host 'La carpeta .venv se creo con un Python no soportado; se vuelve a crear.'
    Remove-Item -Recurse -Force .venv
}
if (-not (Test-Path $ready)) {
    if (-not (Test-Path $venvPy)) {
        $py = Find-Python
        if (-not $py) {
            Write-Host 'Falta Python 3.12. Instalalo desde https://www.python.org/downloads/release/python-3128/ (marca "Add python.exe to PATH") y vuelve a ejecutar .\run.ps1. Un Python mas nuevo (3.14, 3.15) puede seguir instalado; simplemente no se usa.' -ForegroundColor Red
            exit 1
        }
        & $py -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear la carpeta .venv.' }
    }
    & $venvPy -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Fallo la instalacion de los paquetes (mira el error de arriba). Corrigelo y vuelve a ejecutar .\run.ps1.' -ForegroundColor Red
        exit 1
    }
    New-Item $ready -ItemType File | Out-Null
}
# YouTube necesita un entorno de JavaScript (Deno o Node) para ofrecer todas las calidades de video.
# Se vuelve a leer el PATH del registro para encontrar un entorno instalado despues de abrir esta ventana.
$env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
if (-not (Get-Command deno -ErrorAction SilentlyContinue) -and -not (Get-Command node -ErrorAction SilentlyContinue)) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host 'Instalando Deno para que YouTube muestre todas las calidades de video...'
        try { & winget install -e --id DenoLand.Deno --scope user --silent --accept-package-agreements --accept-source-agreements } catch {}
        $env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    }
    if (-not (Get-Command deno -ErrorAction SilentlyContinue)) {
        Write-Host 'No se pudo instalar Deno: YouTube podria ocultar algunas calidades de video. Instalalo desde https://deno.com y vuelve a ejecutar .\run.ps1.' -ForegroundColor Yellow
    }
}
if (-not $env:NEONCLIPPING_PORT) {
    $port = 8770
    $busy = Get-NetTCPConnection -LocalPort 8770 -State Listen -ErrorAction SilentlyContinue
    if ($busy) { $port = 8771 }
    $env:NEONCLIPPING_PORT = "$port"
}
Start-Process "http://127.0.0.1:$env:NEONCLIPPING_PORT"
& $venvPy app.py
