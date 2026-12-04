---
creado: 2026-12-04
titulo: "Pendientes menores del rediseño Pegao: detalles de diseño y preguntas al dueño"
area: product
origen: "aceptación del rediseño Pegao, 2026-12-04"
prioridad: P3
---

## Problema

Hallazgos menores de la revisión final del rediseño. Ninguno rompe una función; se juntan aquí con lo medido.

Diseño:

- Texto de lectura por debajo de 13 px, medido en Crear clips, el estado en vivo, Mis clips y YouTube: `small` de 10 a 11,7 px (por ejemplo `.fb`, `.rb-empty`), `.rb-badge` de 11 px, y botones, contadores y pills de Inter a 12 px (`.mini-btn`, `.rb-chip`, `.count`, `.pill`, `#adv-toggle`). Las etiquetas mono de 11 px están permitidas.
- La tarjeta "Saltar al contenido" (`.skip-link`, `pegao.css:117`) queda fuera de pantalla con `transform`, pero su sombra (`--shadow-pop`) sigue visible en la esquina superior izquierda del tema claro, porque la caja queda entre -52 y -8 px y la sombra se extiende más de 40 px hacia abajo. Se ve como una mancha naranja y gris en las capturas de página completa.
- Varios íconos de la interfaz son emojis (⚡ ✂ 🔥 📱 🔎 🔬) en vez de íconos de contorno. Dependen de la fuente del sistema: en un Chromium sin fuente de emojis se ven como un rectángulo vacío.
- Geist Mono también se usa para el reloj del directo (`.live-clock`), los números de paso (`.step`) y el detalle de errores, más allá de las etiquetas y atajos.
- El punto de "En vivo ahora" en la vista YouTube es ámbar; el resto de la interfaz usa rojo para lo que está en vivo.
- La página `/m` es solo oscura por diseño, y muestra a la vez varios rellenos naranja (duración elegida, "Cortar ahora", "Guardar"). El control `primaries-by-state` no la cubre.
- No hay tarjetas de KPI ni nota de datos ficticios: la aplicación muestra datos del propio usuario.

Comprobaciones del navegador sensibles al reloj (`tests/e2e_ui.py`), sin arreglar:

- `live-panel` espera 3 s el selector de archivos y `i18n` espera 12 s la actividad; no fallaron en las corridas completas, pero dependen del reloj real. (El paso "retry pauses" de `live-card`, que fallaba porque también medía la consulta de `/live-active` cada 8 s, ya mide solo `/live/<id>` desde b63ceea.)
- En una corrida en Windows, en Firefox, en un dispositivo táctil real, con lector de pantalla o con un directo real no se ha probado nada del rediseño.

Preguntas para el dueño (nada de esto es texto de la interfaz que se renderiza, por eso no se tocó):

- `report.py:149-150`: el cuerpo prellenado del issue de GitHub sigue bilingüe inglés y hindi ("What happened / क्या हुआ"). Se ve en la página de GitHub, no en la aplicación.
- `i18n-es.js:9`, `i18n-es.js:1550` y `i18n-es.js:1634` (líneas con `NEONCLIPPING_COOKIES_BROWSER` y `NEONCLIPPING_PEXELS_KEY`) y la guía de `ytdl.py:10-11`: las instrucciones que se muestran al usuario nombran variables de entorno `NEONCLIPPING_*`. Renombrarlas rompería instalaciones existentes.
- `automation.py:103-105`: el webhook envía `"app": "NeonClipping"` y el User-Agent `NeonClipping` a servicios del usuario.
- Los instaladores (`install.ps1`, `install.sh`, `NeonClipping-Setup.bat`, `run.ps1`, `run.sh`), la carpeta de datos, los módulos de Python, las claves de `localStorage` (`neonclipping-preset`, `ajay-crop`) y los PDF de `docs/guide/` conservan el nombre y los créditos anteriores.
- La URL del repositorio para reportar problemas contiene `neonclipping` (`CamiloMaria/neonclipping`, `report.py:16`); el enlace "abrir en GitHub" del diálogo de reporte se arma con ella (`report.py:152`).

Revisión final de toda la rama `pegao-ui` (2026-12-04, sobre 5ab47af; la corrección posterior llegó hasta b63ceea), menores que no entraron en la corrección:

- `shortcut.py:48`, `:62`, `:70`: el botón "Escritorio + menú Inicio" ahora escribe `Pegao.lnk` (`Pegao.command`, `pegao.desktop`) y deja el `NeonClipping.lnk` que crea `install.ps1:223`, así que quien lo pulsa queda con dos accesos directos. Antes reemplazaba el mismo. Arreglo propuesto: borrar solo los nombres viejos exactos que `create()` escribía antes. Visto en el código, no probado en Windows.
- Foco del teclado: después de borrar un clip desde el menú ⋯ de la tarjeta, `refreshLibrary` (`library.js:21`) reconstruye todas las tarjetas y el foco cae en `<body>`. Lo mismo pasa con el botón "Crear clips" del estado vacío (`app.js:183`, `app.js:211`), que cambia de vista y deja el foco en un botón oculto. Ya pasaba en `main`.
- El estado detenido o terminado del directo no enlaza a Mis clips (`app.js:452`, `LIVE_OVER`). La tabla de estados del diseño pide un resumen con enlace; hoy solo se ve el texto del servidor (`live_session.py:395`, `:493`).
- El error de Mis clips no tiene botón "Reintentar" (`app.js:12`, `failLibrary`). Campañas (`campaigns.js:226-230`) y YouTube (`youtube-feed.js:154`) sí lo tienen.
- `library.js:23`: el temporizador de 8 s que limpia el aviso de borrado también borra un recuadro de error que llegue después en el mismo elemento `#lib-msg`.
- `ui-state.js:81-86`: la región `#toasts role=status` se crea junto con el primer aviso ("Copiado"), y `index.html` no la trae. Un lector de pantalla probablemente se salta ese primer aviso. No se midió con lector de pantalla.
- Editor de clips a 1440 px (`editor.css:17`, `:65`): el título del clip (13 px en una columna de 160 px) se sale de su tarjeta y llega a 3 líneas. La etiqueta "Palabras" (53 px) no cabe en la columna fija de 42 px y se mete bajo la pista. Arreglo propuesto: `min-width:0`, recorte a 2 líneas y `grid-template-columns:max-content minmax(0,1fr)`.
- `report.js:4-6`, `:12`: el diálogo de reporte usa `system-ui` en vez de Inter y Roboto Serif, el área de texto va a 12 px en monoespaciada y el fondo es `#000a` fijo en vez de `var(--overlay)`, así que el tema claro recibe un velo negro.
- `pegao.css:196`: a 760 px o menos, `.error-box summary{display:inline-flex}` quita el triángulo de "Detalles", que en el celular parece texto plano.
- `index.html:13`: el texto de ejemplo de `#ai-answers` sigue en inglés y con un ejemplo en hinglish ("bhai plane gir gaya"). `tests/test_i18n_coverage.py` se salta todos los atributos de `textarea`.
- No hay `aria-current` en el elemento activo de la barra lateral, y ninguna vista tiene `<h1>`: los títulos como "Crear clips" son `h2`.
- `/m` en reposo muestra dos rellenos naranja ("▶ Empezar a vigilar" y el segmento "20 s" elegido). DESIGN.md pide el segmento elegido sobre panel con anillo. El botón de inicio usa un nombre distinto al "Empezar a clipear" de la app (`mobile.html:55`, `▶ Start monitoring`).
- Textos dinámicos que siguen en inglés en español: `campaigns.js:74` ("Up to $X" en ofertas variables), `app.js:305` (`aria-label` "See " + título, que el lector de pantalla lee en inglés), `app.js:45` (" · activity N" en las opciones de `#recent`, marcadas `data-i18n="off"`), títulos de reserva ("Skipped moment" en `app.py:635`, "Moment N" en `extras.js:322`) y el mensaje 502 de `/readiness/fix` ("Could not download FFmpeg (no internet?)"), que sale como "Algo falló." con la causa en inglés bajo Detalles. Las sugerencias de arreglo de los errores solo existen en español.
- `#composer-note` (`role=status`) se muestra quitando `hidden` y puede no anunciar el recuadro de error.
- El punto de la barra lateral se detiene cuando falla `/creators`. Con una pestaña en segundo plano (temporizadores frenados) el directo muestra huecos. La reconexión real, Twitch y el paso real a `liveFollow` no se volvieron a probar.
- `youtube-feed.js:154`: la rama "no disponible" también se muestra en la pestaña Guardados cuando no hay guardados y no hubo actualización.
- La navegación con flechas, Inicio y Fin del menú ⋯ no está comprobada. Las tarjetas de `/m` no se rediseñaron.
- A 760 px o menos, `mirror()` dibuja el riel en cada cuadro aunque la vista del editor esté oculta (rendimiento).
- La tarjeta "Actualizaciones / Versión nueva lista" de la barra lateral usa rojo, el color de peligro y de directo, para una oferta de actualización.
- `composer.js:49`: un comentario aún dice que el campo se refleja "bajo la caja del enlace". La primera sección de Opciones coincide con `.section:first-child` y no lleva separador ni margen superior.
- DESIGN.md no lista los tonos del medidor de emoción ni el borde de tiempo de palabra no válido.
- Un clip guardado que se hizo en directo se abre para editar sin pasar a modo video, así que "Empezar a clipear" queda como el botón relleno. Con el directo recordado, pulsar "Crear clips" ilumina "En vivo", porque el elemento iluminado sigue a la fuente en pantalla.

Pruebas que no detectan lo que dicen:

- `tests/e2e_ui.py`: los controles `views` e `inventory` no pueden fallar. La lista de palabras permitidas incluye "reel", "viral" y los nombres de idiomas que se escriben igual en español, en vez de traducirlos. El nombre de descarga de la portada solo se comprueba por atributo; la ruta de la portada no envía `Content-Disposition` (lo afirma una prueba unitaria).
- El conteo de contraste sin resolver se corta en 30 por estado, la expresión de degradados puede leer a medias las paradas de `color-mix`, las capturas son solo del área visible y el control de contraste marca controles deshabilitados.
- `test_index_theme_bootstrap` no comprueba que `pegao.css` cargue último ni las etiquetas meta. La prueba estática de contraste AA solo cubre el tema claro.
- `tests/js/i18n.test.js`: la última prueba deja `globalThis.window` definido. Las zonas nuevas (lista de actividad, título del riel, figcaption, opciones del editor) no tienen par de mutación.
- El recorrido no abre el panel Hook del editor. `hype_label` se pinta crudo y depende de un nodo de texto aparte.
- Las fallas de `VIEW_NEEDS` salen como el traceback de un timeout de Playwright, no como una falla estructurada. El conteo de reintentos por red cambiada solo aparece en stderr, y el diccionario `TRACE` nunca se limpia.
- La rama de recorte por el área visible en `touch-targets` no tiene par de mutación. La comprobación del enlace "Saltar al contenido" no comprueba nada cuando la barra de actualización está visible.
- `test_live_chat_gate` no fija el indicador al umbral real de continuar (cambiarlo a `ready<3` sigue en verde) y tarda unos 28 s. Si falta `chat_armed` (un proceso viejo sirviendo JS nuevo), la pantalla muestra "aprendiendo" para siempre.
- `tests/test_youtube_feed.py` nunca afirma que un canal por defecto esté en la lista (con `channels={}` sigue en verde).
- `tests/test_rebrand.py` dice cubrir "todo texto", pero no cubre lo que entra a `errors.log` por llamadas indirectas (`watchdog.py:52`, `live_store.py:235`, `:280`, `:311`, `watchdog.py:57-58`). Hoy no hay marca vieja ahí.
- `tests/test_phone.py`: el comentario del bloque de la PC atribuye los 404 por recorrido de rutas a la regla de nombre del manejador de fuentes; la barrera probable es el segmento `{name}` del enrutador, que no admite `/`.
- `liveKeepFocus(held)` en `attachLive` (`app.js`) no tiene prueba. La expectativa `["a.rp-a"]` no distingue el enlace de GitHub del de descarga.
- La salida de las pruebas unitarias trae ruido (aviso de OpenCV, `ResourceWarning` de sockets sin cerrar en `test_llm` y `test_report`). `tests/report.json:1754` aún menciona `/donate`.

Revisión de la corrección final (5ab47af..b63ceea), menores:

- `editor.js:430`: las etiquetas del lienzo de encuadre usan `--brand-ink` (#1A1208) sobre una ficha rellena con el tono. En el tema claro da 2,87:1 sobre el tono 5 (#2F55C8) y 2,99:1 sobre el tono 1 (#A14600), para texto de 12 px en peso 600. El tema oscuro está bien (7,4:1 y 7,9:1). Calculado desde el código, sin captura. Ni el control de contraste ni el de apariencia ven los píxeles del lienzo, y DESIGN.md documenta esos tonos solo como texto sobre fondos claros.
- `tests/test_download_names.py:39-40`: `tearDownClass` no quita `NEONCLIPPING_DATA_DIR`, que queda apuntando a una carpeta temporal ya borrada. Las pruebas vecinas sí lo quitan (por ejemplo, `tests/test_host_origin.py:38`).
- `ui-state.js:68`: `captionText` compara con un prefijo simple. Un texto escrito a mano "Pleitos en…" bajo el título "Pleito" pierde el título al copiar. Comparación más estricta: `c === t || c.startsWith(t + '\n')`.
- Un clip sin título recibe dos nombres de archivo distintos. `/library` usa el título de reserva "Pegao clip" (`app.py:138`), así que el MP4 se guarda como `pegao-pegao-clip-<id>.mp4`. El servidor arma el nombre del SRT con el título vacío del registro, así que se guarda como `pegao-<id>.srt`.
- `tests/e2e_ui.py:311-312` (`click_tabs`) todavía se salta en silencio una pestaña oculta, y `tests/e2e_ui.py:326-327` (`advanced_states`) vuelve sin fallar si falta `#adv-toggle`.
- El conteo de botones primarios (`JS_PRIMARIES` en `tests/e2e_ui.py`) ya no cuenta casillas, radios, `summary`, `select` ni `label`. En Creadores, cada interruptor Auto marcado va relleno de naranja (`youtube-feed.css:51`) junto al botón primario `#creator-add`. Falta que el dueño decida si un interruptor cuenta como control relleno.
- `app.js:14` (`failOpening`) depende de `checkVisibility` (Firefox 106 o superior, Safari 17.4 o superior). No se probó en navegadores más viejos.

Preguntas para el dueño que salieron después:

- Valores por defecto de videojuegos: `app.js:63` rellena el texto de la publicación con "#Gaming #Clips" y `wholepass.py:17` le pide a la IA ser "clip scout for short gaming and streaming videos".
- Los tres canales Alofoke extra de `youtube_feed.py` (`CHANNELS`): AlofokeElIluminado, AlofokeMusicSounds y alofokepodcast.

## Solución

Sin definir. Cada punto de diseño es un cambio pequeño de CSS; las preguntas necesitan una decisión del dueño antes de tocar nada.
