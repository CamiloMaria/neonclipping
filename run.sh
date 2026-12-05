#!/usr/bin/env bash
# Lanzador de Pegao (Linux y macOS). La primera vez crea .venv; luego abre la app en http://127.0.0.1:8770
cd "$(dirname "$0")"
# prefiere un Python que los paquetes soporten (3.10 a 3.13); el mas nuevo suele no tener paquetes todavia
PY=python3; for c in python3.12 python3.11 python3.13 python3.10; do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
[ -d .venv ] || { "$PY" -m venv .venv && .venv/bin/pip install -r requirements.txt; }
exec .venv/bin/python app.py
