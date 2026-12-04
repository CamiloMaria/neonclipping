---
creado: 2026-12-03
titulo: "Quedan detalles menores sin arreglar en la primera etapa de clips en vivo"
area: product
origen: "revisiones por tarea y revisión final de la rama live-s1 (clips en vivo para La Casa de Alofoke), 2026-12-03"
prioridad: P3
---

## Problema

La rama `live-s1` (hasta 38afc86) pasó la revisión final sin fallos críticos ni importantes: 451 pruebas, OK (3 omitidas).
Los revisores dejaron aparte estos detalles menores. Ninguno bloquea el merge, pero todos son reales.
Beneficiarios: Camilo y su amigo, que usan el directo; y quien mantenga las pruebas.

### Errores de código poco probables

- **Carreras en las rutas de sesión en vivo.** `app.py:817`, `app.py:822` y `app.py:831` (`/live/{lid}`, `clip-now` y `stop`) comprueban que la sesión existe y luego la buscan de nuevo, sin lock. Si una limpieza borra la sesión entre esos dos pasos, la respuesta es 500 en vez de 404. Arreglo: un solo `LIVE.get(lid)`.
- **Iteración sin copia.** `creators.py:128`, `creators.py:134` y `app.py:813` recorren `live.values()` sin copiarlo.
  - Si otro hilo añade una sesión mientras tanto, el vigilante se salta una pasada, o `/creators` responde 500 una vez.
  - `app.py:715` ya usa `list(...)`; copiar ese patrón.
- **Cooldown saltado.** La limpieza de sesiones puede borrar la sesión que un creador paró a mano antes de que se guarde el motivo de parada. Entonces no se aplica el cooldown de ese creador.
  - Casi inalcanzable: antes de la siguiente pasada del vigilante tendrían que empezar y terminar 3 sesiones más.
- **Línea a medias en el registro del chat.** Si el disco se llena a mitad de una escritura, `live_session.py:196` (`_flush_chatlog`) deja una línea sin terminar.
  - El siguiente lote se pega a esa línea.
  - Si pasa en la primera escritura, la cabecera sale duplicada.
  - Si el archivo se borra a mitad de sesión, se vuelve a crear sin cabecera.
  - El lector de datos de ajuste tendrá que saltarse las líneas rotas.
- **Parada lenta.** El `time.sleep(0.5)` dentro del bucle del chat (`live_session.py:259`) puede retrasar una parada hasta 0,5 s.
- **Paréntesis sin cerrar.** `phone.py:47` (`host_allowed`) acepta `'[::1'`. Es inofensivo: solo nombra el loopback.
- **`last_live` se queda viejo.** No se actualiza mientras se graba. La fila del creador ya muestra "recording", así que no se nota.

### Pruebas que faltan (el código funciona; nada lo vigila)

- La limpieza de sesiones no prueba sesiones `ended` y `error` sin clips pendientes. Una mutación que deja de limpiarlas sigue en verde.
- Nada prueba que `start_error` se borre tras un arranque correcto. Tampoco se prueba la cola de stderr cuando Twitch no imprime nada por stdout.
- La comprobación de límite antes de cada reintento en `live_session.py:356` (`_reconnect`) no tiene prueba. Es redundante con la del bucle de espera, así que su mutación sigue en verde.
- Nada prueba que `chatlog_error` se borre cuando una escritura sale bien.
- En `captions.py`, nada prueba que el error se borre tras una descarga que repara.

### Interfaz y textos

- La nota "Use my current layout" de la sección de creadores en `app.js` no dice que ahora también guarda la duración del clip, el gancho y los subtítulos.
- `creatorOpts` sobrescribe el gancho guardado del creador con el valor del panel. El panel es el único lugar que lo escribe, así que es coherente, pero conviene decirlo en la UI.
- La expresión de la duración del clip se repite en `extras.js:245`, en otro punto de `extras.js` y en `app.js:321`.
- Hasta que exista la tarjeta de salud, una comprobación fallida, por ejemplo el control anti-bots de YouTube durante Alofoke, se ve en la UI como "offline".
  - Esa tarjeta llega en una etapa posterior.
  - Allí también deben verse los errores de arranque, de chat y del registro del chat, los clips por temporizador saltados y el modelo de reserva de subtítulos.
- `README.md:141`: el enlace directo a `NeonClipping-Setup.bat` se abre como texto en el navegador. Hay que decir "Guardar enlace como".
- `docs/index.html` sigue apuntando al proyecto original. Solo importa si el fork activa GitHub Pages.

### Pruebas de extremo a extremo y avisos

- `tests/e2e_phone.py:141` cierra el servidor con `taskkill`, que solo existe en Windows.
  - En Linux falla y deja huérfanos el servidor de prueba y el grabador streamlink.
  - Para pasar 39/39 en Linux hubo que sustituir `taskkill` por un script que mata el árbol de procesos.
- `tests/e2e.py:54` llama a `ffprobe` por el PATH, pero la app usa la copia de `static_ffmpeg`. Sin ese directorio en el PATH, la prueba falla.
- La suite emite avisos de sockets sin cerrar: 6 en 53fecba y 7 en 38afc86. Todos son sockets TCP cerrados tarde al importar, y ningún módulo nuevo los emite solo.

## Solución

Arreglos pequeños y separados. El orden sugerido es primero las carreras de `/live/{lid}` y la copia de `live.values()`, luego las pruebas que faltan.

Para el teardown de `tests/e2e_phone.py`:

- En Linux, matar el grupo de procesos (`start_new_session=True` y luego `os.killpg`).
- En Windows, mantener `taskkill`.
- En `tests/e2e.py`, tomar `ffprobe` de `static_ffmpeg` como hace la app.
