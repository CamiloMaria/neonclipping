---
creado: 2026-12-04
titulo: "Una respuesta de la IA que es solo un número rompe el repaso de un video subido"
area: product
origen: "revisión de tareas de la rama live-s4s5 (repaso con IA), 2026-12-04; el fallo ya estaba en main 37cd5c8"
prioridad: P3
archivos:
  - "wholepass.py:64 (proposals: dice que nunca lanza por un fallo del modelo)"
---

## Problema

`proposals` toma `out.get('clips')` si la respuesta es un objeto y, si no, usa la respuesta tal cual. Cuando el modelo responde JSON válido que es solo un número (por ejemplo `3`), el modo de video subido intenta recorrerlo y lanza `TypeError`. Su docstring promete que nunca lanza por un fallo del modelo, así que el análisis del video falla en vez de saltarse esa ventana.

El modo en vivo (`on_window`) ya marca esa ventana como fallida. Beneficiario: quien sube un video para recortar.

## Solución

En el modo de video, tratar como lista vacía cualquier `raw` que no sea lista, igual que el modo en vivo. Agregar una prueba con un modelo falso que responde `3`.
