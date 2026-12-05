---
creado: 2026-12-03
titulo: "El PC del amigo aún no recibe los clips en vivo y falta la hora de Alofoke grabada para ajustar"
area: product
origen: "cierre de la primera etapa de clips en vivo, 2026-12-03 (main 60d7207 subido al fork)"
prioridad: P1
---

## Problema

La primera etapa de clips en vivo ya está en `main` del fork (60d7207). El CI pasó las pruebas unitarias en Windows, Ubuntu y macOS (run 47263297638, lanzado a mano). Pero quedan dos pasos manuales que solo Camilo y su amigo pueden hacer:

1. **Migrar el PC del amigo (Windows).** Su instalación todavía apunta al proyecto original, así que **Update now** no le trae nada.
   - Actualización 2026-12-04 (según Camilo): el PC del amigo ya sigue el fork, así que cada push a `main` le llega como actualización. El amigo no está disponible para probar antes de un push. Las comprobaciones de abajo siguen sin hacerse.
   - Con instalador: descargar `NeonClipping-Setup.bat` del fork (https://raw.githubusercontent.com/CamiloMaria/neonclipping/main/NeonClipping-Setup.bat) en una carpeta sin `install.ps1` y ejecutarlo. Conserva `data/`, `models/` y los ajustes (lista `KEEP` en `updater.py`).
   - Con `git clone`: `git remote set-url origin https://github.com/CamiloMaria/neonclipping` y luego `git pull`.
   - Comprobar:
     - sus clips y ajustes siguen ahí;
     - `app\.neon_version` coincide con el HEAD de `main` del fork;
     - **Update now** dice que está al día;
     - desde su teléfono, con el acceso directo *NeonClipping (phone access)*, entra con el PIN por la IP de su red. Esto prueba que el control de Host acepta su dirección LAN.
2. **Grabar una hora instrumentada de Alofoke** en el PC que se usará para ajustar. Es requisito para las etapas siguientes (ajuste del umbral y de los clips por hora).
   - Iniciar una sesión manual desde el panel Live, durante 60 minutos o más. Las sesiones manuales conservan la grabación.
   - Justo al terminar, copiar `data/chatlogs/<archivo>.jsonl` y la lista de ids de sus clips (de `/live/<id>`) a `data/tuning/`. `prune_chatlogs` borra registros de más de 7 días, pero no revisa esa carpeta.
   - Comprobar que la copia tiene el mismo número de líneas que el original.

Beneficiarios: el amigo, que hoy no tiene la versión nueva, y las próximas etapas, que necesitan datos reales para ajustar.

## Disparador

Hacerlo ya. La hora de Alofoke debe hacerse en un día con directo activo.

## Alternativas y compromisos

- El trigger `push` del workflow `tests` no se disparó en el fork, que nunca había tenido ningún run. El run se lanzó con `gh workflow run test.yml -R CamiloMaria/neonclipping --ref main`. Antes de pedirle al amigo que actualice en el futuro, repetir esa comprobación.
- En ese mismo run, el job `install.sh (ubuntu-latest)` quedó más de 20 minutos en el paso `ffmpeg (Linux)` (instalar ffmpeg en el runner), antes de ejecutar nada del proyecto; al cerrar la sesión seguía en curso. Revisar su resultado en https://github.com/CamiloMaria/neonclipping/actions/runs/47263297638 y, si falló por el runner, relanzarlo; `install.sh (macos-latest)` pasó.
