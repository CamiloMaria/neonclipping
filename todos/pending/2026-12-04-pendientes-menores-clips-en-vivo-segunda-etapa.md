---
creado: 2026-12-04
titulo: "Quedan detalles menores sin arreglar en la segunda etapa de clips en vivo"
area: product
origen: "revisiones por tarea, revisión final y prueba real de la rama live-s2s3 (almacén de clips, limpieza automática, transcripción continua, prueba de velocidad), 2026-12-04"
prioridad: P3
---

## Problema

La rama `live-s2s3` (hasta a8a5b7f) pasó la revisión final después de una ronda de arreglos: 538 pruebas, OK (3 omitidas). Los revisores dejaron aparte estos detalles menores. Ninguno bloquea el merge, pero todos son reales.

**Biblioteca**
- `library.js:86` muestra "Deleted N clip(s)" e ignora `pending`. Un clip con un archivo bloqueado sale como "Deleted 0 clip(s)" sin explicación.
- Una versión anterior que queda en `pending` solo se puede reintentar con su propio id (`storage.py`, la comprobación de que el id tenga registro). La interfaz debería reintentar con los ids de `pending`.

**Almacén y limpieza (`live_store.py`)**
- No tienen prueba propia:
  - el error de versión de `live.db` (`user_version` distinto);
  - el registro de los `OSError` en `live_remove` y en `_remove`.
- En modo degradado (cuando `live.db` no abre) no se crean filas. Las grabaciones de esas sesiones no se borran nunca solas, y `STORE_TRIED` mantiene el fallo hasta reiniciar.
- `on_end` corre cuando para la grabación, aunque todavía falte cortar algún clip retrasado. El margen de 6 h y `using()` lo cubren.
- Una versión anterior con fila en el almacén, borrada junto con su descendiente, no se reintenta si su archivo estaba bloqueado. Hoy ningún código crea ese estado.
- Ninguna prueba demuestra el `_inside` de la carpeta de sesión ni `status == 'done'` en `eligible`. Hay respaldo: el patrón del nombre de carpeta, y `rmtree` rechaza enlaces simbólicos.
- Con `CLIP_EXPIRY` encendido, el bucle de caducidad y el de disco pueden intentar dos veces el mismo clip bloqueado en una pasada. Hay que compartir `tried` antes de encenderlo.
- Una fila `done` cuyo `.json` falta pero cuyo `.mp4` sigue nunca se cierra como `gone`. Hoy no ocurre.
- Con `report=None` (el valor por defecto de `janitor_pass`), un fallo al registrar o al borrar una carpeta se pierde. El único llamador real sí pasa `report`.
- `delete_clips` vuelve a leer todos los registros en cada borrado, y `_close_vanished` revisa los archivos de cada fila `done` en cada pasada. Importa cuando se encienda la caducidad.

**Transcripción continua (`live_transcript.py`)**
- La unión por punto medio dejó pasar una palabra repetida en 1 de 29 costuras. En la prueba real fue "A" a 182.51 s y a 183.0 s: los dos trozos la ubicaron con 0.5 s de diferencia. Encaja con el ajuste al borde del trozo previsto para la etapa de momentos.
- La protección de hindi solo mira el último trozo. En una sesión con idioma automático, un clip sobre un tramo en hindi podría no pasar a hinglish.
- Un modelo que no se puede cargar reintenta cada 30 s sin un motivo propio en el estado, hasta que aparece "behind".
- `prune_daily` no cuenta ni reporta los archivos que no pudo borrar; se reintentan en la siguiente pasada.
- No tienen prueba: las ramas de `extract_audio` sin ffmpeg y por tiempo agotado, y en `speed_test` el fallo del render y el fallo de Whisper.
- El "ahora" del transcriptor sale del reloj (`sess.now()`), no del largo real de la grabación. Si los segmentos llegan con más de unos 5.5 s de retraso, podrían perderse palabras al final de un trozo. No se ha medido.

**Whisper**
- La transcripción continua puede cargar un segundo modelo en la GPU mientras otro la usa. `_load` pasa en silencio a CPU si falla la carga en GPU. No se ha demostrado.

**Arranque y pruebas**
- En Windows, `release_lock` suelta el bloqueo de `live.lock` cerrando el archivo, sin `LK_UNLCK` explícito. Microsoft documenta que ese desbloqueo puede tardar. Medido el 2026-12-04 en Windows con Python 3.14.10, con dos procesos reales:
  - con el bloqueo tomado, el segundo proceso no lo consigue;
  - justo después de cerrarlo, sí.

  No se vio la demora, pero no está descartada bajo carga. Si aparece, se arregla con una línea.
- Una copia de la app que no tiene `live.lock` sigue atendiendo y puede abrir `live.db` sin reconciliar. Solo se saltan la reconciliación y la limpieza.
- La suite completa escribe `data/errors.log` en la carpeta `data/` del repositorio, con líneas `start-up: [Errno 2] No such file or directory: '<tmp>/live.lock'`. Algún módulo deja `A.DATA` apuntando a una carpeta temporal ya borrada antes de que otro entre en `lifespan`. Ningún módulo lo hace corriendo solo.
- `README.md` dice "187 checks", pero `tests/REPORT.md` dice "292 of 292". Esto ya estaba antes de esta rama.
- Los 14 avisos `ResourceWarning` de sockets y los 3 avisos `WARN` de OpenCV en la salida de la suite ya estaban antes, en 261baec.

**Base de datos de trabajos (código del autor original)**
- `jobs.py:26` (`connect`) abre una conexión SQLite nueva en cada llamada. Los llamadores la usan con `with self.connect() as db`, que solo hace commit y nunca la cierra. La conexión se libera cuando el recolector de basura la recoge. En Windows, un archivo SQLite con un handle abierto no se puede borrar ni reemplazar: es el mismo fallo que tenía `live_store.Store` al abrir un `live.db` dañado, corregido en esta rama. No se ha medido que pase con `jobs.sqlite3`.

**Sin medir**
- WAL de SQLite en una carpeta de datos movida a una unidad de red, con `neon_paths.json`.
- Cuánto disco ocupan 6 h de grabaciones del watcher en el PC 24/7.
