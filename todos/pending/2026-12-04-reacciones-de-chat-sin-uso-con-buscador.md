---
creado: 2026-12-04
titulo: "Las reacciones del chat en vivo (risas, \"js\", calavera) no influyen en los momentos"
area: product
origen: "revisión de tareas de la rama live-s4s5 (momentos en vivo), 2026-12-04"
prioridad: P3
archivos:
  - "live_session.py:45 (LIVE_REACTIONS: patrones de risa dominicana, js, 💀)"
  - "live_session.py:215 (cuenta reacciones por cubo de 10 s)"
---

## Problema

La sesión cuenta las reacciones del chat por cubo (`self.reactions`). Usa `KINDS` y los patrones propios del directo, `LIVE_REACTIONS`: "jajaja", "js", "💀".

Cuando la sesión tiene el buscador de momentos conectado (`note_bucket`), solo le pasa el conteo de mensajes, los autores y los pagos. Las reacciones solo afectan el texto del motivo de un pico de chat cuando no hay buscador. En producción, con el buscador siempre conectado, esos patrones no hacen nada.

Hay además dos huecos conocidos en los patrones:
- `jajaj`, que termina en una j suelta, ya no cuenta como risa;
- `js` solo cuenta cuando es el mensaje entero, así que `js js` y `xd js` no cuentan.

## Solución

Decidirlo en la calibración: pasar las reacciones a `note_bucket` (por ejemplo, para dar tipo al pico de chat) o quitar `LIVE_REACTIONS`.

## Depende de

La calibración de los detectores de chat.
