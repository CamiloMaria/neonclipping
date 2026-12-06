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
- Pruebas intermitentes medidas el 2026-12-04, todas anteriores a las últimas rondas: `live-panel` "Enter on the button did not open the file chooser" falló 1 de 6 en una copia limpia de b7a2231 y 1 vez en la corrida completa de 31a37c9 sobre la carpeta vacía. `library` "Tab out: focus fell to the page body" falla 3 de 10 en una copia limpia de 31a37c9. `load` con `right-bar.js` abortado abrió una vez a los 5,79 s en vez de unos 2,5 s; 4 repeticiones dieron 2,53 a 2,55 s. `test_live_chat_gate.test_armed_only_after_six_non_empty_buckets` falló en 2 corridas completas de la suite unitaria con servidores de prueba encendidos, y pasa con ellos apagados y 8 de 8 sola.
- El recorrido `views` de `tests/e2e_ui.py` no intercepta `/campaigns/deals`, así que el servidor descarga las ofertas reales del sitio de Content Rewards. Además, cada carga de página consulta `/youtube-feed`, y el servidor actualiza la lista desde YouTube. La batería depende de la red en esos dos puntos.
- En una corrida en Windows, en Firefox, en un dispositivo táctil real, con lector de pantalla o con un directo real no se ha probado nada del rediseño.

Nombre anterior fuera de la interfaz. El dueño decidió el 2026-12-04 renombrar solo lo visible, y eso se hizo en 31a37c9 y d3eaa3c: los mensajes de los instaladores y lanzadores están en español con el nombre Pegao, el webhook envía `"app": "Pegao"` y el User-Agent `Pegao`, y el issue de GitHub sale solo en español. Se quedan con el nombre anterior, a propósito y por compatibilidad:

- las variables de entorno `NEONCLIPPING_*` que nombran las instrucciones (`i18n-es.js` con `NEONCLIPPING_COOKIES_BROWSER` y `NEONCLIPPING_PEXELS_KEY`, y la guía de `ytdl.py:10-11`);
- las carpetas de instalación y de datos, los módulos de Python y las claves de `localStorage` (`neonclipping-preset`, `ajay-crop`);
- los nombres de archivo de los que dependen enlaces y pruebas (`NeonClipping-Setup.bat`, `Start-NeonClipping*.bat`, `neonclipping.ico`);
- la URL del repositorio `CamiloMaria/neonclipping` (`report.py:16`, y el enlace "abrir en GitHub" de `report.py:152`).

Los PDF de `docs/guide/` siguen con el nombre y los créditos anteriores.

Revisión final de toda la rama `pegao-ui` (2026-12-04, sobre 5ab47af; la corrección posterior llegó hasta b63ceea), menores que no entraron en la corrección:

- Resuelto en e4c9b60 y d3eaa3c: el botón "Escritorio + menú Inicio" (`shortcut.py`) dejaba un segundo acceso directo con el nombre anterior. Ahora borra solo los nombres exactos que escribía antes, y el instalador hace lo mismo con los suyos.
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

Revisión visual del diseño (2026-12-04, sobre 9a31b9c), detalles de pulido que no entraron en la ronda de arreglos:

- Tamaño del título de cada vista: 30 px en Crear clips, Mis clips y Editor de clips, pero 33,6 px en YouTube y Creadores. A 375 px mide 26, 25,6 y 30 px. El título de Mis clips además queda unos 30 px más abajo (visto en capturas, no medido). Una sola regla para el `h2` de cada vista (30 px; 26 px a 760 px o menos) y un mismo margen superior.
- El lema del pie (`main > footer span`) lleva `letter-spacing: 1px` sobre minúsculas, solo aparece en Crear clips y Mis clips, y su texto es de ambiente, no de utilidad. Quitarlo, o quitarle el espaciado, y usar el mismo pie en todas las vistas o en ninguna.
- El título de Mis clips es un titular publicitario a dos tonos ("Tus clips, *listos para usar.*") mientras la navegación dice "Mis clips". Titularlo "Mis clips", en un solo color.
- Detalles del texto: el paso 3 dice "Prensa Hacer clips" (en otros lugares "pulsa") y el paso 2 dice "Elegir" entre imperativos ("Elige"). Hay un espacio antes del punto en "acceso desde el teléfono . Windows". Los cargadores usan tres puntos en vez de "…" ("Revisando YouTube...", "Revisando las campañas abiertas...", "Esperando una sesión en vivo..."). Las horas siguen la configuración del navegador ("Actualizado 5:34 PM" con `lang=es`; con `es-DO` sale "5:34 p. m."). El ejemplo del glosario usa inglés ("pulis" → "police"). Mis clips vacío dice "Exporta un momento" mientras la acción se llama de otra forma.
- El estado "no disponible" de YouTube repite "YouTube no está disponible por ahora. Se reintenta automáticamente." dos veces y aun así dice "No hay directos entre los creadores revisados." Mostrar un solo mensaje con "Intentar de nuevo" y ocultar el contenido de las secciones.
- "Descargar MP4" es un botón con borde en las tarjetas de Mis clips, pero un enlace de texto en la tarjeta del directo. Los `<video>` de los clips no tienen póster, así que se ven cajas grises hasta que carga el video. Dos `<canvas>` no tienen etiqueta ni `aria-hidden`.
- Seis puntos medios en la línea de resumen y en los datos de las tarjetas. En una herramienta es aceptable; el resumen se leería mejor como fichas.
- Ampliaciones a puntos de arriba: también son íconos emoji 🤖 🧰 🗑 ☑. En la barra derecha, un H4 "Posición" sigue directo al H2 de la página, sin H3 de por medio. Mis clips no tiene búsqueda ni filtro de texto, algo que hará falta cuando la biblioteca crezca.

Revisión de las rondas de arreglos de diseño y de decisiones del dueño (9a31b9c..b950b66), menores:

- La prueba de foco de Actividad no distingue el arreglo en "Reintentar": con el `replaceChildren` incondicional de vuelta sigue en verde en Chromium headless. Sí distinguen el arreglo "Detalles", "Copiar texto" y "Cancelar" en una fila que cambia.
- Las pruebas de `mountRows` en `tests/js/primary.test.js` usan un anfitrión falso sin DOM real, así que no ven lo que pasa al quitar y volver a insertar nodos.
- La comprobación `load` con `i18n.js` abortado no puede fallar por inglés, porque la compuerta de primera pintura no espera al traductor. Solo prueba que la página no queda en blanco.
- (Lo de `game=''` en `test_wholepass` quedó arreglado en 11a1958: ahora formatea con un `game` no vacío.) Las pruebas de la tarjeta de Campañas y del texto por defecto de la publicación solo leen el código, no comprueban el comportamiento.
- `test_shortcut` en Windows: el PowerShell falso crea el `.lnk`, y eso es lo que satisface la comprobación `link.exists()`. La llamada real a `CreateShortcut` nunca corre.
- En Actividad, "Reintentar" queda deshabilitado si el POST falla y la fila no cambia (ya pasaba antes). `#composer-summary` tiene `role=status`, así que se vuelve a anunciar en cada cambio.
- `NeonClipping-Setup.bat` está guardado con fines de línea LF y `.gitattributes` no tiene regla para `*.bat`. Nunca se ha ejecutado en cmd.
- Los User-Agent de `updater.py:27` y `llm.py:41`, `:165` siguen diciendo `NeonClipping`. El servicio del llavero `NeonClipping Social` se dejó igual a propósito: renombrarlo dejaría huérfanos los inicios de sesión guardados. El README y `docs/index.html` siguen con el nombre viejo, y no se regeneraron las capturas de `docs/guide/`.
- El banner del instalador ya no dice "By Ajay K Meena", porque la prueba de cambio de nombre marca el nombre del autor original. La atribución sigue en LICENSE y NOTICE.
- Ninguno de los instaladores ni lanzadores `.ps1`, `.bat` y `.sh` se ha ejecutado en Windows ni macOS. El texto es ASCII a propósito (sin tildes), porque PowerShell 5.1 y cmd leen mal otras codificaciones.

Preguntas al dueño ya respondidas (Camilo, 2026-12-05):

- Textos de videojuegos: se adaptó lo visible a programas en vivo (e6eb7a4, 9ecf1da, 11a1958, fa8be62). Los ids internos (`game`, `gaming`, `gta`) no cambiaron, así que los ajustes guardados siguen sirviendo. "Game aware" y "Game sounds" quedan apagados por defecto, también para quien ya usaba la app. "Game sounds" ahora sí se lee (fb8404e): apagado, los disparos y explosiones no suman. El filtro "Gaming" de Campañas sigue porque viene del catálogo externo.
- Canales de `youtube_feed.py`: se quedan los cuatro canales Alofoke.

Cambio de textos de videojuegos y "Game sounds" (1890190..677b72c), menores:

- Para evitar que frases comunes cambiaran el encuadre o el estilo, se ajustaron las reglas del asistente (`assistant.py:24`, `:28`). Ahora ignoran en silencio frases naturales que antes sí entendía:
  - de encuadre: "set only please", "switch to set only now", "show only the set please", "set only without captions", "only the set is visible";
  - de estilo: "make captions neon", "captions in neon", "caption style neon", "neon text", "neon look".
  - Hoy ninguna pantalla llama a `/assistant`, así que no afecta a nadie. Si se conecta, hay que aceptar esas variantes y fijarlas en `tests/test_assistant.py`.
- `smart.py:285-286`: con "Game aware" apagado, `excite.game_events` todavía añade " · game: …" a la razón de un clip. No cambia la puntuación. Para cortarlo hay que pasar el indicador por las dos llamadas a `smart.find`.
- `highlights.py:118`: con "Game sounds" apagado, los pesos no se reparten de nuevo. La señal suma 0,87, o 0,8 sin movimiento, y con transcripción el texto pesa un poco más. El orden entre picos de audio y de movimiento no cambia.
- `highlights.py:128`: ninguna prueba fija por separado el filtro que quita "game sounds" de la razón. Es redundante con la señal en cero, y con la señal en cero la razón nunca aparece.
- `wholepass.py:18` todavía le dice al modelo que LOUD marca "a bang". Con "Game sounds" apagado, LOUD es solo volumen.
- `tests/test_game_sounds.py:9` (`test_gunfire_and_boom_stand_out`) necesita `ffmpeg` en el PATH. Sin él da error en vez de saltarse.
- `test_live_store OpenFailure.test_a_database_from_another_version_is_closed_after_the_failure` falló una vez en una corrida completa: vio 3 conexiones y esperaba 1. Pasa sola y en la corrida siguiente.
- El nombre en inglés del encuadre ("Host + set") no dice lo mismo que el español ("Invitado + set"), que ya estaba en el diccionario. Falta decidir un solo nombre.
- La línea de encuadres del README y `docs/index.html` ("Made for gamers and streamers") siguen hablando de videojuegos.
- La preparación de Whisper para hindi (`DEVA_PROMPT`) se reescribió, pero no se ha probado con audio hindi real.

Tarjeta del directo que dice de dónde salen los clips (593366f..a0c58f7), menores:

- La página pública y la guía siguen prometiendo que la app corta un clip en cada pico del chat: `docs/index.html:108` ("cuts a clip around every spike") y `:112` ("clips the chat spikes by itself"), `docs/guide/build_guides.py:261`, y `README.md:227` (los largos del teléfono empiezan "a few seconds before the chat peak"). Desde que el buscador de momentos va en cada sesión, el detector de picos ya no corta nada. Lo mismo dicen el script viejo `live/live_clip.py` y la prueba antigua citada en `README.md:207`.
- `i18n-es.js` conserva entradas que ya no tienen texto de origen ("Chat spikes", "Watching the chat for spikes.", "Chat spikes only", el patrón "Learning the usual chat speed" y los patrones de la línea de estado con "spikes", con sus ejemplos en `tests/js/pattern-samples.js`). No molestan, pero se pueden limpiar.
- Nadie que hable español como lengua materna ha revisado los textos nuevos de la tarjeta (por ejemplo "Próxima lectura: ahora", "Modo respaldo: …").
- La fase `warmup` conserva su id, pero ya se ve igual que `recording`, porque la velocidad normal del chat ya no decide cuándo se corta.
- `moments.keywords` solo se probó con el transcriptor de prueba (ninguno, leyendo, en pausa). No se ha probado con un transcriptor real que se atrase o se caiga.
- `test_live_chat_gate.test_armed_only_after_six_non_empty_buckets` falló una vez en una corrida completa (prueba de reloj real) y pasó sola tres veces y en la corrida siguiente.
- Nada de esto se ha probado con un directo real, y `mobile.html` no se ha recorrido en un navegador.

Mezcla de la Bandeja de main en el rediseño (70b16be..2bb3971), menores:

- Las descargas de la Bandeja se guardan como `pegao-live-<id>.mp4` (`bandeja.js:329`, `:448`, `:537`; `bandeja-phone.js:287`, `:323`). El resto de Pegao nombra las descargas por el título del clip (`fileName()`, como en `mobile.html:113` y en Mis clips).
- El contador de "Bandeja" en el menú lateral no queda pegado a la derecha: `#side-bandeja .lv-navcount{float:right}` (`live.css:40`) no tiene efecto dentro del `.nav` flex de `pegao.css:101`. El ítem usa además un símbolo de texto, sin el ícono `.ico` ni el `data-hue` de los demás.
- Un corte fallido en el directo muestra el genérico "Algo falló." con el mensaje original en inglés en Detalles. No hay una entrada del diccionario para "Could not cut the clip from the recording: …".
- Al editar o descargar un clip del directo ya no se puede desde el panel del directo, como en main. Descargar se hace desde la Bandeja; editar, solo después de Conservar, desde Mis clips. Las estrellas de calificación se quitaron en main a propósito.
- La primera corrida sembrada de e2e se quedó unos 10 minutos en `primaries-by-state` después de una recarga por "network changed while the page loaded". No se repitió en tres corridas completas posteriores, y no se diagnosticó.
- No se ha probado la Bandeja con clips de verdad, ni el teléfono por una red local real con PIN.
- Ninguna prueba fija que el aviso de un corte fallido salga una sola vez por clip: si se quita la guarda `liveFailedSeen.has(i)` (`app.js:507`), el aviso se rehace y hace `scrollIntoView` en cada consulta de 2 s, y la prueba e2e sigue en verde. Hace falta cerrar el aviso, consultar otra vez y comprobar que sigue cerrado.
- El diccionario tiene `'Could not cut the clip from the recording:'` (`i18n-es.js:1269`), pero el mensaje real lleva detrás el texto de ffmpeg y nunca coincide. Un patrón `/^Could not cut the clip from the recording: (.+)$/` junto a `i18n-es.js:1750` diría qué falló en vez de "Algo falló.".
- Si un corte falla mientras la sesión está en error (`app.js:507` frente a `:471`), el aviso del clip y el error de la sesión se turnan cada 2 s. Es raro y sigue el patrón de `app.js:514` y `:522`.
- El commit 99531dc deja en rojo el `crawl` de e2e hasta d340942. En HEAD está bien, pero un `git bisect` que caiga entre los dos vería un fallo falso.

## Solución

Sin definir. Cada punto de diseño es un cambio pequeño de CSS. Las preguntas al dueño ya tienen respuesta; lo que queda es trabajo menor.
