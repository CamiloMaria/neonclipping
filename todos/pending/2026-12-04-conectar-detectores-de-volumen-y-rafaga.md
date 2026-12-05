---
creado: 2026-12-04
titulo: "Los detectores de volumen y de ráfaga de frases existen pero ningún código los usa en vivo"
area: product
origen: "revisión de tareas de la rama live-s4s5 (momentos en vivo), 2026-12-04"
prioridad: P2
archivos:
  - "live_moments.py (loud_marks, short_burst: construidos y probados, sin llamador en la sesión en vivo)"
---

## Problema

Camilo decidió el 2026-12-04 que todos los detectores se construyen, pero que solo las palabras clave quedan encendidas. Chat, volumen, ráfaga y pagos quedan apagados hasta calibrarlos. `loud_marks` y `short_burst` existen y tienen pruebas unitarias. Sin embargo, ninguna tarea de la etapa los conecta a la sesión en vivo: no reciben niveles de audio ni líneas de transcripción en directo.

Si alguien enciende `loud` o `burst` en las opciones, no pasa nada y no aparece ningún aviso. Beneficiario: Camilo, que quiere clips de pleitos y gritos.

## Solución

Conectarlos en la etapa de calibración, con la hora marcada por Camilo:
- `loud_marks` necesita los niveles de audio por segundo de la grabación en curso;
- `short_burst` necesita las líneas del transcriptor continuo.

Mientras no estén conectados, la opción debería rechazarse o decir que no hace nada.

## Depende de

La calibración de umbrales con una hora real marcada a mano.
