---
creado: 2026-12-05
titulo: "Quedan detalles menores sin arreglar en la bandeja de clips en vivo"
area: product
origen: "revisiones por tarea, revisión de diseño y revisión final de la rama live-s6 (bandeja de revisión en PC y teléfono, ajustes En vivo), 2026-12-05"
prioridad: P3
---

## Problema

La rama `live-s6` (hasta d1d4612) pasó la revisión final después de una ronda de arreglos: 750 pruebas de Python OK (3 omitidas) y 24 de JS, en d1d4612. Los revisores dejaron aparte estos detalles menores. Ninguno bloquea el merge, pero todos son reales. Beneficiario: Camilo, que revisa los clips desde la bandeja.

**Tienda y limpieza (`live_store.py`, `storage.py`)**
- El filtro de disco no exige `created_at <= now` ni `now >= since`. Solo importa si el reloj retrocede (`live_store.py`, filtro de presión de disco).
- Un `expiry_since` guardado como `nan` o `inf` apaga la caducidad sin aviso, y un NULL lanza `TypeError`. Habría que tratar valores no finitos o vacíos como ilegibles. Solo ocurre si alguien edita la base a mano.
- Si al borrar un clip falla el borrado de un archivo secundario, el clip queda `done` y `new` sin algunos de sus archivos, y un Guardar posterior lo acepta. Ya pasaba antes de esta rama y es raro.

**Rutas (`live_routes.py`)**
- Descartar en lote corre `learn.record` y el reajuste una vez por clip (hasta 500 reajustes). Una revisión sola lee el JSON del clip hasta 3 veces.
- El manejador de `ValueError` lee `store.clip()['review']` sin comprobar `None`. Solo fallaría si la fila desapareciera, y la tienda nunca borra filas. El camino de carrera perdida que la tienda convierte en 409 no tiene prueba de ruta.
- Una carrera corta entre la nueva comprobación de Regenerar y `os.replace` puede dejar un `<id>.json` huérfano si la limpieza borra el clip en ese instante.
- `valid_settings` responde 500 si `model` llega con un tipo no comparable (por ejemplo, una lista), en `b['model'] not in models`.
- `storage.HEX` usa `^...$` con `.match`, que acepta un salto de línea al final. Es inofensivo porque la búsqueda en la base va antes de armar la ruta. Ya existía.
- Al exportar con glosario, `fix_text` une con espacios y pierde los saltos de línea de `post_caption`. Regenerar sí los conserva. Ya existía.

**Bandeja en PC (`bandeja.js`, `bandeja-core.js`, `live.css`)**
- La consulta periódica del escritorio solo se protege con las comprobaciones de `gen` dentro de `bandeja.js`. Ninguna prueba las fija. La regla equivalente del teléfono sí tiene prueba (`staleAnswer` en `tests/js/bandeja-core.test.js`).
- Cambiar de pestaña a mitad de una decisión puede dejar la fila visible sin decidir hasta la próxima carga; un segundo Guardar recibe un 409 que se maneja. `busy` bloquea Guardar un momento tras cambiar de pestaña.
- El estado de error deja los contadores viejos en la cabecera.
- El texto dice "1 clips": la tabla de textos no tiene singulares. Lo mismo en `batch.partial` e `inbox.all_done` ("1 clips hoy").
- El contador "Se borran hoy" de la cabecera ignora el filtro de categoría. Los clips que entran en la ventana de 24 h se anuncian como "clips nuevos". La ayuda muestra G/D/C aunque las teclas de letra estén apagadas.
- Tras cambiar de pestaña a mitad de un lote, el `finally` llama `refocus(true)` y puede quitar el foco al control que el usuario eligió. Escape durante un lote y luego un fallo total vuelve a mostrar el panel (ya existía). Un trozo fallido informa como rechazados los ids que no se enviaron (los totales están bien) y los vuelve a leer en grupos de 50.
- `live.css` usa `--info-*`, `--brand-soft` y `--shadow-pop`, que vienen del bloque copiado de Pegao.
- Con el panel "Más" abierto a 1060x800, Regenerar texto queda bajo el borde de la pantalla.
- El botón flotante "Report a problem" (`#rp-btn`) tapa el borde derecho de Guardar a 1000x800 (x 707-720). El árbol de accesibilidad estrecho muestra un "!" suelto en el reproductor que no sale de `bandeja.js`.

**Teléfono (`bandeja-phone.js`, `bandeja-phone.html`, `mobile.html`)**
- Decidir no sube "revisados hoy": el texto de vacío puede estar mal hasta 15 s.
- Los contadores se ajustan dos veces si se cambia de pestaña o categoría a mitad de una decisión, y `load()` limpia `busy` en pleno vuelo.
- El mensaje de un 409 se queda bajo el clip siguiente.
- La tarjeta de `mobile.html` no toma sus textos de `BandejaCore.t` (decisión de Camilo pendiente; haría falta otra etiqueta script).
- Sin relleno de zona segura abajo cuando el pie está oculto (`.lv-phone-main`).
- El `aria-label` "i de n" oculta el texto visible; hay un `aria-label` en un div sin rol; el foco va a `body` tras la última decisión.
- La firma de la lista de guardados no incluye la hora, la categoría ni la duración, así que el texto de caducidad puede quedar viejo.
- Un clip guardado con `post_text` vacío muestra un bloque vacío y el respaldo de copiar no selecciona nada.
- El enlace Deshacer también aparece en la pestaña Guardados.
- `#p-post` no tiene rol. El video ocupa 42 % de alto a propósito para que el texto se vea.

**Ajustes En vivo y panel en vivo (`live-settings.js`, `app.js`, `app.py`, `modes.js`)**
- La consulta de avisos sigue cada 3 s después de cerrar el diálogo.
- Tras guardar, el foco cae a `body` y la región de estado se recrea.
- La copia editada de un clip en vivo guardado tiene id nuevo y vuelve a mostrar estrellas (`app.py` `/library`, `reedit.py`).
- Los títulos de `#live-grid` no llevan `data-i18n="off"`: importa tras el merge con Pegao.
- El código de la píldora de salud está duplicado entre `live-settings.js` y `bandeja.js`.
- Los errores de la prueba de velocidad y de red salen en inglés (`app.py`).
- Pegar en el campo de palabras clave une lo pegado con la palabra a medio escribir.
- La pista del campo se pierde de `aria-describedby` tras un error.
- Un cambio rápido de pestaña puede mostrar el panel de Automatización bajo la pestaña En vivo (`modes.js`, `autoPane` después de un `await`; ya existía).
- El recuadro de fallo al cargar los ajustes no tiene "Detalles".
- No hay progreso visible durante la prueba de velocidad; el selector de idioma de un creador puede tardar hasta 8 s en reflejar un cambio.
- Falta `aria-expanded` en el botón de posición del escritorio.

**Diseño (se resuelve en parte con el merge de Pegao)**
- Las fuentes del bloque de tokens (Inter, Roboto Serif, Geist Mono) no se cargan en esta rama.
- Dos sistemas visuales conviven en el diálogo de ajustes y en el panel en vivo.
- No hay escala de espaciado (14 valores sueltos).
- Los roles de los botones Copiar, Descargar, Siguiente y Deshacer, y el formato de pestañas y contadores, cambian entre pantallas.
- Los avisos emergentes no se anuncian, no se pausan al pasar el ratón y no reciben foco.
- El umbral estrecho de 900 px deja una columna de texto de 182-264 px; el diseño fija 900 px, así que es una pregunta de diseño.
- La página del teléfono no tiene marca del producto.
- Los chips de categoría con 0 clips tienen el mismo peso que los demás.
- El anillo de foco cian del anfitrión aparece en casillas pulsadas con el ratón.

## Solución

Sin definir como conjunto. Cada punto es pequeño; se pueden tomar por grupo (teléfono, ajustes, diseño tras Pegao).
