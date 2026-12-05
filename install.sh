#!/usr/bin/env bash
# Instalador de Pegao para macOS y Linux.
# Se prueba automaticamente en macOS y Ubuntu (GitHub Actions: pestana Actions). El mantenedor todavia no lo ha ejecutado en su propia Mac.
# Necesita: python3 (3.10 o mas), ffmpeg, curl y unzip. No instala paquetes del sistema: te dice lo que falta.
# Todo queda en ~/NeonClipping. Borra esa carpeta para desinstalar.
set -e
DIR="${NEONCLIPPING_DIR:-$HOME/NeonClipping}"
ZIP="${NEONCLIPPING_ZIP:-https://github.com/CamiloMaria/neonclipping/archive/refs/heads/main.zip}"
say() { printf '\n==> %s\n' "$1"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "Falta: $1. $2"; MISSING=1; }; }

say "Paso 1/4 - Revisando tu computadora"
MISSING=0
need python3 "Instala Python 3.10 o mas (macOS: brew install python; Ubuntu: sudo apt install python3 python3-venv python3-pip)"
need ffmpeg "Instala FFmpeg (macOS: brew install ffmpeg; Ubuntu: sudo apt install ffmpeg)"
need curl "Instala curl"
need unzip "Instala unzip (Ubuntu: sudo apt install unzip)"
[ "$MISSING" = "1" ] && { echo; echo "Instala las herramientas que faltan y vuelve a ejecutar esto."; exit 1; }
# Usa un Python que los paquetes soporten (3.10 a 3.13). El Python mas nuevo (por ejemplo el de Homebrew) a veces aun no tiene
# paquetes, y 'pip install' fallaba en una Mac recien configurada; por eso se busca primero uno soportado.
PY=""
for c in python3.12 python3.11 python3.13 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "Tu Python es $(python3 --version 2>&1). Pegao necesita Python 3.10 a 3.13 (los paquetes aun no soportan versiones mas nuevas)."
  echo "Instala uno:  macOS: brew install python@3.12     Ubuntu: sudo apt install python3.12 python3.12-venv"
  echo "Luego vuelve a ejecutar este instalador."
  exit 1
fi
"$PY" -c "import venv" 2>/dev/null || { echo "Falta el modulo venv (Ubuntu: sudo apt install python3-venv)."; exit 1; }
echo "OK: $($PY --version), $(ffmpeg -version | head -1 | cut -c1-30)"

say "Paso 2/4 - Descargando Pegao"
TMP="$(mktemp -d)"
curl -fsSL "$ZIP" -o "$TMP/nc.zip"
unzip -q "$TMP/nc.zip" -d "$TMP"
mkdir -p "$DIR/app"
cp -R "$TMP"/neonclipping-*/. "$DIR/app/"
rm -rf "$TMP"

say "Paso 3/4 - Instalando paquetes (de 3 a 6 minutos)"
cd "$DIR/app"
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install --upgrade pip --quiet
.venv/bin/pip install -r requirements.txt --quiet
.venv/bin/python -c "import fastapi, uvicorn, yt_dlp, numpy, cv2, faster_whisper, PIL; print('imports ok')"

say "Paso 4/4 - Script de inicio"
cat > "$DIR/start.sh" <<EOF
#!/usr/bin/env bash
cd "$DIR/app"
PORT="\${NEONCLIPPING_PORT:-8770}"
(sleep 4; (command -v open >/dev/null && open "http://127.0.0.1:\$PORT") || (command -v xdg-open >/dev/null && xdg-open "http://127.0.0.1:\$PORT") || true) &
exec .venv/bin/python app.py
EOF
chmod +x "$DIR/start.sh"

echo
echo "INSTALACION TERMINADA."
echo "Abrir Pegao:  $DIR/start.sh    (luego abre http://127.0.0.1:8770)"
echo "Uso: 1) pega el enlace de un video  2) pulsa 'Hacer clips'  3) mira el clip y pulsa 'Descargar MP4'."
echo "Opcional: instala Ollama (ollama.com) y ejecuta 'ollama pull llama3.2:3b' para titulos con IA."
[ "${NEONCLIPPING_NO_START:-0}" = "1" ] && exit 0    # lo usa la prueba automatica: solo instala
echo "Abriendo Pegao..."
exec "$DIR/start.sh"
