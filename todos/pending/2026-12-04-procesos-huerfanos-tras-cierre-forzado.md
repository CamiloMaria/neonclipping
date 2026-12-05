---
creado: 2026-12-04
titulo: "Si la app se cierra de golpe, streamlink y ffmpeg siguen corriendo solos"
area: product
origen: "prueba real de 15 minutos sobre el directo de Alofoke, rama live-s2s3 (046b4aa), 2026-12-04"
prioridad: P2
---

## Problema

Se mató la app con SIGKILL dos veces durante un clip en vivo, para probar la recuperación tras una caída. Las dos veces sus procesos hijos siguieron vivos:

- `streamlink` siguió grabando el directo en `live_<id>/recording.ts`. Nadie lo para, así que la grabación crece sin límite hasta que alguien lo mata a mano.
- En la segunda prueba, el `ffmpeg` que cortaba el clip terminó solo después de la caída y escribió el archivo del corte.

Al reiniciar, `reconcile` marcó la fila del clip como `failed`, borró el corte y cerró la sesión, así que esa parte funciona. Pero si el `ffmpeg` huérfano termina después de la reconciliación, su corte queda en `data/` y nada lo vuelve a revisar: `reconcile` solo lee filas en `rendering`.

También pasa con un cierre ordenado. El 2026-12-05, en la rama `live-s4s5` (de736b5), se paró la app con SIGTERM durante una sesión en vivo. Uvicorn terminó bien ("Application shutdown complete"), pero `streamlink` siguió escribiendo `live_<id>/recording.ts` casi 15 minutos, hasta que se mató a mano. El `finally` del `lifespan` de `app.py` detiene la salud, pero no las sesiones en vivo.

Esto ya pasaba antes de esta rama: los procesos se lanzan sin ligarlos a la vida de la app (`live_session.py`, `_spawn`).

Beneficiario: quien deja el PC grabando sin mirar (el PC del amigo, 24/7).

## Solución

Sin definir. Opciones a evaluar:

- En Windows, meter los hijos en un Job Object con "kill on job close".
- En Linux, usar `prctl(PR_SET_PDEATHSIG)`.
- Al arrancar, buscar y terminar procesos `streamlink` y `ffmpeg` cuya salida apunte a una carpeta `live_*` de una sesión que ya no existe.
