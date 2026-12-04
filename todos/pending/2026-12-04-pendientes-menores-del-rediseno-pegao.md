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

- `live-card`, paso "retry pauses" (`tests/e2e_ui.py:1765`): exige que la segunda pausa entre reintentos sea al menos 1,5 veces la primera. En una corrida completa sobre un directorio vacío midió 3,6 s y 3,9 s y falló; la misma comprobación sola, un minuto después, pasó. Es una medida de tiempo real, no un defecto de la pantalla.
- `live-panel` espera 3 s el selector de archivos y `i18n` espera 12 s la actividad; no fallaron en esta corrida, pero dependen del mismo reloj.

Preguntas para el dueño (nada de esto es texto de la interfaz que se renderiza, por eso no se tocó):

- `report.py:149-150`: el cuerpo prellenado del issue de GitHub sigue bilingüe inglés y hindi ("What happened / क्या हुआ"). Se ve en la página de GitHub, no en la aplicación.
- `i18n-es.js:9`, `i18n-es.js:1550` y `i18n-es.js:1634` (líneas con `NEONCLIPPING_COOKIES_BROWSER` y `NEONCLIPPING_PEXELS_KEY`) y la guía de `ytdl.py:10-11`: las instrucciones que se muestran al usuario nombran variables de entorno `NEONCLIPPING_*`. Renombrarlas rompería instalaciones existentes.
- `automation.py:103-105`: el webhook envía `"app": "NeonClipping"` y el User-Agent `NeonClipping` a servicios del usuario.
- Los instaladores (`install.ps1`, `install.sh`, `NeonClipping-Setup.bat`, `run.ps1`, `run.sh`), la carpeta de datos, los módulos de Python, las claves de `localStorage` (`neonclipping-preset`, `ajay-crop`) y los PDF de `docs/guide/` conservan el nombre y los créditos anteriores.
- La URL del repositorio para reportar problemas contiene `neonclipping` (`CamiloMaria/neonclipping`, `report.py:16`); el enlace "abrir en GitHub" del diálogo de reporte se arma con ella (`report.py:152`).

## Solución

Sin definir. Cada punto de diseño es un cambio pequeño de CSS; las preguntas necesitan una decisión del dueño antes de tocar nada.
