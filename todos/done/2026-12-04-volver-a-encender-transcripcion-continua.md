---
creado: 2026-12-04
titulo: "Una prueba de velocidad fallida apaga la transcripción continua y no hay forma de volver a encenderla"
area: product
origen: "revisión final de la rama live-s2s3 (segunda etapa de clips en vivo), 2026-12-04"
prioridad: P2
cerrado: 2026-12-05
estado: "completado — Ajustes → En vivo tiene el interruptor de transcripción continua; una prueba que pasa la vuelve a encender (`tests/test_live_speed.py` test_passing_test_turns_rolling_transcription_back_on) y el resultado guardado por modelo sobrevive al reinicio (`tests/test_live_settings.py` test_speed_results_survive_restart); 750 pruebas OK en d1d4612 de live-s6"
---

## Problema

Si `POST /live/speed-test` falla para el modelo que se usa, el ajuste `live_transcript` pasa a `off` en ese PC. Lo decidió Camilo el 2026-12-03. En esta etapa:

- Ninguna ruta lo vuelve a poner en `on`.
- Una prueba posterior que pasa tampoco lo enciende. La prueba `test_failed_test_turns_rolling_transcription_off_on_this_pc` lo comprueba a propósito.
- `GET /live/speed-test` solo muestra el resultado guardado en memoria. Después de reiniciar la app, `last` sale vacío aunque `speed_test:<modelo>` esté guardado en `live.db`.

Una prueba anulada (`void: true`, porque se estaban haciendo clips o exportando) no apaga nada. Pero una prueba lenta por otra causa sí lo apaga para siempre.

## Disparador

Etapa de la bandeja de entrada, que trae la pantalla de la prueba de velocidad.

## Solución

Sin definir. La pantalla de la prueba debería:

- leer `speed_test:<modelo>` de `live.db`;
- dejar volver a encender la transcripción continua;
- decidir si una prueba que pasa la enciende de nuevo.
