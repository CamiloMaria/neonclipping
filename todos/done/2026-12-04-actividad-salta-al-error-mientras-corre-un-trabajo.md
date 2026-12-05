---
creado: 2026-12-04
titulo: "La lista de Actividad mueve la página al recuadro de error y cierra Detalles mientras corre un trabajo"
area: product
origen: "revisión de la corrección final del rediseño Pegao, 2026-12-04"
prioridad: P2
archivos:
  - "composer.js:251-254 (si cambia el HTML de la lista, la reconstruye y llama a showError en cada recuadro ya montado)"
  - "ui-state.js:62 (showError hace scrollIntoView del recuadro)"
  - "jobs.py:93 (el trabajo en curso reescribe `updated` cada 0,4 s)"
cerrado: 2026-12-05
estado: "completado — ab7627d arma las filas fuera de la página y conserva los recuadros de error; 0c2c086 evita reinsertar filas que no cambiaron, para no perder el foco; el control activity-stable de `tests/e2e_ui.py` (página abajo, Detalles abierto, 17 consultas de la cola con un trabajo avanzando) dejó la posición fija (1564 → 1564) en ambos temas y pasó en b950b66 sobre datos vacíos y con datos; al volver al `innerHTML` con `showError` se pone en rojo (1515 → 980, Detalles cerrado)"
---

## Problema

En Crear clips, con Avanzado > Herramientas abierto, la lista de Actividad se reconstruye cada vez que cambia su HTML. Mientras un trabajo corre, el porcentaje cambia en cada consulta, así que se reconstruye en cada actualización. Cada reconstrucción llama a `showError` sobre recuadros ya montados en la página, y `showError` hace `scrollIntoView`. La persona que está más abajo en la página es llevada de vuelta al recuadro de error, y el "Detalles" que había abierto se cierra.

Medido a 1440 px, con un trabajo fallido de las últimas 3 horas y otro en curso cuyo progreso avanzaba. La página empezó al final (y=2044). Tras 3 actualizaciones estaba en y=991, con el recuadro de error arriba del área visible y Detalles cerrado. Control con el mismo montaje, pero sin nada cambiando: la página siguió en y=2044 y Detalles siguió abierto.

La lista de la cola (`app.js:638`) también cierra Detalles en cada consulta de 2 s mientras corre un trabajo de la cola, porque `updated` cambia en cada lectura y con él la firma JSON. Esa lista no mueve la página, porque llama a `showError` sobre un nodo todavía no montado.

El comentario del código ("un recuadro abierto sigue abierto") solo se cumple cuando no corre ningún trabajo. Lo introdujo 4abcd42, que pasó las filas de error de Actividad a `showError`. No se probó a 390 px ni en Firefox.

## Solución

Armar las filas fuera de la página y montarlas después, como hace `refreshQueue`, para que `showError` no mueva la página. Además, reconstruir los recuadros de error solo cuando cambian las filas de error, no el progreso, y lo mismo para la firma de la cola. Va con una prueba en `tests/e2e_ui.py`: página al final, Detalles abierto, un trabajo en curso que avanza; después de varias actualizaciones, ni la posición ni Detalles cambian.
