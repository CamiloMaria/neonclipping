# Instalador de Pegao con un clic para Windows (PowerShell 5.1 o mas nuevo, sin permisos de administrador).
# Que hace: revisa tu PC, instala lo que falte (Python, FFmpeg), descarga Pegao, crea un entorno privado de Python,
# crea un acceso directo en el escritorio, abre la app y la muestra en tu navegador.
# Todo queda en una sola carpeta (por defecto: %LOCALAPPDATA%\NeonClipping). Borra esa carpeta para desinstalar.
# Es texto plano a proposito: puedes leer cada linea antes de ejecutarla.
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'NeonClipping'),
    [string]$ZipUrl = 'https://github.com/CamiloMaria/neonclipping/archive/refs/heads/main.zip',
    [string]$SourceDir = '',          # para desarrolladores: copia la app desde una carpeta local en vez de descargarla
    [switch]$NoStart,                 # solo instala, no abre la app
    [switch]$Yes,                     # responde "si" a las preguntas opcionales (librerias de GPU, Ollama)
    [switch]$SkipOptional,            # responde "no" a las preguntas opcionales
    [switch]$NoShortcut               # no crea el acceso directo del escritorio (para pruebas)
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'      # las descargas son mucho mas rapidas en Windows PowerShell
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

function Say($m)  { Write-Host "  $m" }
function Step($m) { Write-Host ""; Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m)   { Write-Host "  OK  $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  !!  $m" -ForegroundColor Yellow }
function Ask($q) {
    if ($Yes) { return $true }
    if ($SkipOptional) { return $false }
    $a = Read-Host "  $q (s/n)"
    return ($a -match '^(s|S|y|Y)')
}
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Real-Python {
    # un python 3.10 a 3.13 que funcione (3.14 o mas nuevo aun no tiene paquetes para algunas librerias) y que NO sea el atajo de Microsoft Store
    $cands = @()
    foreach ($n in @('python', 'python3')) {
        $c = Get-Command $n -ErrorAction SilentlyContinue
        if ($c -and $c.Source -notmatch 'WindowsApps') { $cands += $c.Source }
    }
    $cands += @(Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object FullName)
    $cands += @(Get-ChildItem "$env:ProgramFiles\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object FullName)
    foreach ($p in $cands) {
        try {
            $v = & $p -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and [version]$v -ge [version]'3.10' -and [version]$v -lt [version]'3.14') { return $p }
        } catch {}
    }
    return $null
}
function Download($url, $out) {
    Say "descargando $([IO.Path]::GetFileName($out)) ..."
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $out
}

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$log = Join-Path $InstallDir 'install.log'
try { Start-Transcript -Path $log -Append | Out-Null } catch {}

Write-Host ""
Write-Host "  INSTALACION DE PEGAO" -ForegroundColor Magenta
Write-Host "  Pega un enlace y obten clips 9:16 con subtitulos. Gratis, local y de codigo abierto."
Write-Host "  Carpeta de instalacion: $InstallDir"

try {
    # ---- 0. revisar la PC
    Step "Paso 1/6 - Revisando tu computadora"
    if (-not [Environment]::Is64BitOperatingSystem) { throw "Pegao necesita Windows de 64 bits." }
    $drive = (Get-Item $InstallDir).PSDrive
    $freeGB = [math]::Round($drive.Free / 1GB, 1)
    Say ("Windows: " + [Environment]::OSVersion.VersionString + " | disco libre en " + $drive.Name + ": " + $freeGB + " GB")
    if ($freeGB -lt 6) { throw "Hacen falta al menos 6 GB libres en el disco (ahora hay $freeGB GB). Libera espacio y vuelve a ejecutar." }
    $hasGpu = $false
    if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        $g = & nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>$null
        if ($LASTEXITCODE -eq 0 -and $g) { $hasGpu = $true; Say "GPU NVIDIA: $g" }
    }
    if (-not $hasGpu) { Say "No se encontro una GPU NVIDIA: Pegao usara el procesador (es mas lento, pero funciona)." }

    # ---- 1. python
    Step "Paso 2/6 - Python"
    $py = Real-Python
    if ($py) { Ok "Python encontrado: $py" }
    else {
        Say "No se encontro Python; lo estoy instalando (unos 3 minutos)..."
        $done = $false
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            try {
                & winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Null
                Refresh-Path; $py = Real-Python; if ($py) { $done = $true }
            } catch {}
        }
        if (-not $done) {
            $installer = Join-Path $env:TEMP 'python-3.12-installer.exe'
            Download 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' $installer
            Start-Process -FilePath $installer -ArgumentList '/quiet', 'InstallAllUsers=0', 'PrependPath=1', 'Include_test=0', 'Include_launcher=0' -Wait
            Refresh-Path; $py = Real-Python
        }
        if (-not $py) { throw "No se pudo instalar Python. Instala Python 3.12 desde python.org y vuelve a ejecutar este archivo." }
        Ok "Python instalado: $py"
    }

    # ---- 2. ffmpeg (copia portatil dentro de la carpeta de instalacion, sin tocar el PATH)
    Step "Paso 3/6 - FFmpeg (para cortar el video)"
    $ffbin = ''
    $ffOnPath = (Get-Command ffmpeg -ErrorAction SilentlyContinue) -and (Get-Command ffprobe -ErrorAction SilentlyContinue)
    $ownFf = Join-Path $InstallDir 'ffmpeg\bin'
    if (Test-Path (Join-Path $ownFf 'ffmpeg.exe')) { $ffbin = $ownFf; Ok "FFmpeg ya esta en esta carpeta." }
    elseif ($ffOnPath) { Ok "FFmpeg ya esta instalado en la computadora." }
    else {
        $zip = Join-Path $env:TEMP 'ffmpeg-essentials.zip'
        Download 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' $zip
        $tmp = Join-Path $env:TEMP 'ffmpeg-unpack'
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive -Path $zip -DestinationPath $tmp -Force
        $root = Get-ChildItem $tmp -Directory | Select-Object -First 1
        New-Item -ItemType Directory -Force -Path (Join-Path $InstallDir 'ffmpeg') | Out-Null
        Copy-Item (Join-Path $root.FullName 'bin') (Join-Path $InstallDir 'ffmpeg') -Recurse -Force
        Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
        $ffbin = $ownFf; Ok "FFmpeg instalado."
    }

    # ---- 2b. un entorno de JavaScript: sin el, YouTube oculta algunas calidades de video y puede bloquear descargas (se intenta, sin garantia)
    if (-not (Get-Command deno -ErrorAction SilentlyContinue) -and -not (Get-Command node -ErrorAction SilentlyContinue)) {
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Say "Instalando Deno (un entorno de JavaScript pequeno que YouTube necesita)..."
            try { & winget install -e --id DenoLand.Deno --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Null; Refresh-Path } catch { Warn "No se pudo instalar Deno (no pasa nada; algunos videos podrian bajar con menos calidad)." }
        } else { Warn "No hay winget: si YouTube da poca calidad, instala Deno desde deno.com." }
    }

    # ---- 3. la app
    Step "Paso 4/6 - Descargando Pegao"
    $app = Join-Path $InstallDir 'app'
    New-Item -ItemType Directory -Force -Path $app | Out-Null
    if ($SourceDir) {
        Get-ChildItem $SourceDir -Force | Where-Object { $_.Name -notin @('.venv', 'data', '__pycache__', '.git') } | ForEach-Object { Copy-Item $_.FullName $app -Recurse -Force }
    } else {
        $zip = Join-Path $env:TEMP 'neonclipping-main.zip'
        Download $ZipUrl $zip
        $tmp = Join-Path $env:TEMP 'neonclipping-unpack'
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive -Path $zip -DestinationPath $tmp -Force
        $root = Get-ChildItem $tmp -Directory | Select-Object -First 1
        Get-ChildItem $root.FullName -Force | ForEach-Object { Copy-Item $_.FullName $app -Recurse -Force }
        Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (-not (Test-Path (Join-Path $app 'app.py'))) { throw "No se encontraron los archivos de la app (falta app.py). Revisa tu conexion a internet." }
    try {
        $sha = (Invoke-WebRequest -UseBasicParsing -Uri 'https://api.github.com/repos/CamiloMaria/neonclipping/commits/main' -Headers @{ Accept = 'application/vnd.github.sha'; 'User-Agent' = 'Pegao-installer' } -TimeoutSec 10).Content
        if ($sha -is [byte[]]) { $sha = [Text.Encoding]::ASCII.GetString($sha) }
        $sha = ([string]$sha).Trim()
        if ($sha.Length -eq 40) { Set-Content -Path (Join-Path $app '.neon_version') -Value $sha -Encoding ASCII -NoNewline }
    } catch {}
    Ok "Archivos de la app: $app"

    # ---- 4. entorno privado de python
    Step "Paso 5/6 - Instalando paquetes (de 3 a 6 minutos, tomate un cafe)"
    $venvPy = Join-Path $app '.venv\Scripts\python.exe'
    if (-not (Test-Path $venvPy)) { & $py -m venv (Join-Path $app '.venv'); if ($LASTEXITCODE -ne 0) { throw "No se pudo crear el entorno virtual." } }
    & $venvPy -m pip install --upgrade pip --quiet 2>$null
    & $venvPy -m pip install -r (Join-Path $app 'requirements.txt') --quiet
    if ($LASTEXITCODE -ne 0) { throw "Fallo la instalacion de los paquetes. Revisa tu conexion a internet y vuelve a ejecutar (es seguro repetirlo: solo se hace lo que falta)." }
    & $venvPy -c "import sys; sys.path.insert(0, r'$app'); import compat, fastapi, uvicorn, yt_dlp, numpy, cv2, faster_whisper, PIL; print('imports ok')"
    if ($LASTEXITCODE -ne 0) {
        # causa mas comun: falta el runtime de Microsoft Visual C++ (no se pudo cargar ctranslate2.dll)
        Warn "Los paquetes no se pudieron cargar. Instalo el runtime de Microsoft Visual C++ y vuelvo a intentar..."
        if (Get-Command winget -ErrorAction SilentlyContinue) { & winget install -e --id Microsoft.VCRedist.2015+.x64 --silent --accept-package-agreements --accept-source-agreements | Out-Null }
        else { $vc = Join-Path $env:TEMP 'vc_redist.x64.exe'; Download 'https://aka.ms/vs/17/release/vc_redist.x64.exe' $vc; Start-Process $vc -ArgumentList '/install','/quiet','/norestart' -Wait }
        & $venvPy -c "import sys; sys.path.insert(0, r'$app'); import compat, fastapi, uvicorn, yt_dlp, numpy, cv2, faster_whisper, PIL; print('imports ok')"
        if ($LASTEXITCODE -ne 0) { throw "Los paquetes siguen sin cargar. Reinicia Windows y vuelve a ejecutar la instalacion; si sigue igual, adjunta install.log en un issue de GitHub." }
    }
    Ok "Paquetes listos."

    # ---- extras opcionales
    Step "Extras opcionales (te pregunto antes)"
    if ($hasGpu -and (Ask "Instalo las librerias de la GPU NVIDIA (~1.2 GB)? Hacen mas rapidos los subtitulos de videos sin subtitulos propios (Twitch/MP4)")) {
        & $venvPy -m pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*" --quiet
        if ($LASTEXITCODE -eq 0) { Ok "Librerias de GPU instaladas." } else { Warn "No se instalaron las librerias de GPU (no pasa nada; se usara el procesador)." }
    }
    $hasOllama = [bool](Get-Command ollama -ErrorAction SilentlyContinue)
    $wantModel = $false
    if (-not $hasOllama) {
        if (Ask "Instalo Ollama + llama3.2:3b (~2.5 GB) para titulos con IA y mejor seleccion de clips?") {
            if (Get-Command winget -ErrorAction SilentlyContinue) {
                & winget install -e --id Ollama.Ollama --silent --accept-package-agreements --accept-source-agreements | Out-Null
                Refresh-Path
            } else { Warn "No hay winget: instala Ollama desde ollama.com y luego ejecuta: ollama pull llama3.2:3b" }
            $hasOllama = [bool](Get-Command ollama -ErrorAction SilentlyContinue)
            $wantModel = $true
        } else { Say "Sin Ollama: la app funciona, pero los titulos y ganchos seran mas simples (puedes instalarlo despues)." }
    } else {
        $have = (& ollama list 2>$null) -join "`n"
        if ($have -match 'llama3\.2:3b') { Ok "Ollama y el modelo de IA ya estan instalados." }
        elseif (Ask "Ollama ya esta instalado. Descargo el modelo de IA llama3.2:3b (~2 GB)?") { $wantModel = $true }
    }
    if ($wantModel -and $hasOllama) {
        try { & ollama pull llama3.2:3b; Ok "Modelo de IA listo." } catch { Warn "No se pudo descargar el modelo. Ejecuta despues: ollama pull llama3.2:3b" }
    }

    # ---- script de inicio + acceso directo del escritorio
    Step "Paso 6/6 - Acceso directo e inicio"
    $startBat = Join-Path $InstallDir 'Start-NeonClipping.bat'
    $pathLine = if ($ffbin) { "set `"PATH=$ffbin;%PATH%`"" } else { 'rem FFmpeg ya esta en el PATH' }
    $bat = @(
        '@echo off',
        'title Pegao (cierra esta ventana para apagarlo)',
        'if not defined NEONCLIPPING_PORT set NEONCLIPPING_PORT=8770',
        $pathLine,
        'powershell -NoProfile -Command "try{Invoke-WebRequest -UseBasicParsing http://127.0.0.1:%NEONCLIPPING_PORT%/healthz -TimeoutSec 2 | Out-Null; exit 0}catch{exit 1}"',
        'if %errorlevel%==0 (',
        '  start "" http://127.0.0.1:%NEONCLIPPING_PORT%',
        '  exit /b 0',
        ')',
        "cd /d `"$app`"",
        'start "" /min powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 90;$i++){try{Invoke-WebRequest -UseBasicParsing http://127.0.0.1:$env:NEONCLIPPING_PORT/healthz -TimeoutSec 2 | Out-Null; Start-Process http://127.0.0.1:$env:NEONCLIPPING_PORT; break}catch{Start-Sleep 1}}"',
        "`"$venvPy`" app.py"
    )
    Set-Content -Path $startBat -Value $bat -Encoding ASCII
    # el mismo script de inicio con el control desde el celular activado (escucha en la red de la casa y pide PIN; mira el README)
    $phoneBat = Join-Path $InstallDir 'Start-NeonClipping-Phone.bat'
    Set-Content -Path $phoneBat -Value (@($bat[0], $bat[1], 'set NEONCLIPPING_LAN=1') + $bat[2..($bat.Count - 1)]) -Encoding ASCII
    if (-not $NoShortcut) { try {
        $desk = [Environment]::GetFolderPath('Desktop')
        $sh = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desk 'Pegao.lnk'))
        $sh.TargetPath = $startBat; $sh.WorkingDirectory = $InstallDir; $sh.Description = 'Pegao - clips 9:16 con subtitulos'; $sh.Save()
        $sh2 = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desk 'Pegao (acceso desde el celular).lnk'))
        $sh2.TargetPath = $phoneBat; $sh2.WorkingDirectory = $InstallDir; $sh2.Description = 'Pegao con control desde el celular (misma red Wi-Fi, con PIN)'; $sh2.Save()
        # los accesos directos con el nombre anterior de esta misma carpeta se borran, solo por nombre exacto
        foreach ($old in @('NeonClipping.lnk', 'NeonClipping (phone access).lnk')) { Remove-Item -LiteralPath (Join-Path $desk $old) -ErrorAction SilentlyContinue }
        Ok "Se creo el acceso directo 'Pegao' en el escritorio."
        Ok "Tambien se creo 'Pegao (acceso desde el celular)': sirve para controlar el clipping en vivo desde el celular."
    } catch { Warn "No se pudo crear el acceso directo del escritorio. Archivo de inicio: $startBat" } }

    Stop-Transcript | Out-Null
    Write-Host ""
    Write-Host "  INSTALACION TERMINADA" -ForegroundColor Green
    if ($NoShortcut) { Write-Host "  La proxima vez: haz doble clic en $startBat y se abrira en el navegador (http://127.0.0.1:8770)." }
    else { Write-Host "  La proxima vez: haz doble clic en 'Pegao' en el escritorio y se abrira en el navegador (http://127.0.0.1:8770)." }
    Write-Host "  Uso: 1) pega el enlace de un video  2) pulsa 'Hacer clips'  3) mira el clip y pulsa 'Descargar MP4'."
    Write-Host $(if ($NoShortcut) { "  Para desinstalar: borra la carpeta $InstallDir." } else { "  Para desinstalar: borra la carpeta $InstallDir y los accesos directos del escritorio." })
    if (-not $NoStart) {
        Say "Abriendo Pegao..."
        $env:Path = $(if ($ffbin) { "$ffbin;" } else { '' }) + $env:Path
        Start-Process -FilePath $startBat -WindowStyle Minimized
        Write-Host "  El navegador se abrira en unos segundos. Si no se abre: http://127.0.0.1:8770"
    }
} catch {
    try { Stop-Transcript | Out-Null } catch {}
    Write-Host ""
    Write-Host "  LA INSTALACION FALLO" -ForegroundColor Red
    Write-Host "  Causa: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  Archivo de registro: $log"
    Write-Host "  Ayuda: muestra este registro y el error a un asistente de IA, o abre un issue en GitHub: github.com/CamiloMaria/neonclipping"
    exit 1
}
