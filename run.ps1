# NeonClipping launcher (Windows). Creates .venv on first run, starts the app, opens the browser.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Test-Supported($exe) {
    # 3.10 to 3.13 only: newer Pythons have no onnxruntime wheels yet, so faster-whisper cannot install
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
    Write-Host 'The .venv folder was built with an unsupported Python; rebuilding it.'
    Remove-Item -Recurse -Force .venv
}
if (-not (Test-Path $ready)) {
    if (-not (Test-Path $venvPy)) {
        $py = Find-Python
        if (-not $py) {
            Write-Host 'Python 3.12 is missing. Install it from https://www.python.org/downloads/release/python-3128/ (tick "Add python.exe to PATH"), then run .\run.ps1 again. A newer Python (3.14, 3.15) can stay installed; it is just not used.' -ForegroundColor Red
            exit 1
        }
        & $py -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the .venv folder.' }
    }
    & $venvPy -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Installing the packages failed (see the error above). Fix it and run .\run.ps1 again.' -ForegroundColor Red
        exit 1
    }
    New-Item $ready -ItemType File | Out-Null
}
# YouTube needs a JavaScript runtime (Deno or Node) to offer every video quality.
# Re-read PATH from the registry so a runtime installed after this window opened is found too.
$env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
if (-not (Get-Command deno -ErrorAction SilentlyContinue) -and -not (Get-Command node -ErrorAction SilentlyContinue)) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host 'Installing Deno so YouTube shows every video quality...'
        try { & winget install -e --id DenoLand.Deno --scope user --silent --accept-package-agreements --accept-source-agreements } catch {}
        $env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    }
    if (-not (Get-Command deno -ErrorAction SilentlyContinue)) {
        Write-Host 'Deno could not be installed: YouTube may hide some video qualities. Install it from https://deno.com and run .\run.ps1 again.' -ForegroundColor Yellow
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
