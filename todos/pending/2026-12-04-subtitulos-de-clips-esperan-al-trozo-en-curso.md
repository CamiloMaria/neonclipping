---
creado: 2026-12-04
titulo: "Los subtítulos de un clip en vivo tardan 15-33 s porque esperan al trozo de transcripción en curso"
area: product
origen: "prueba real de 15 minutos sobre el directo de Alofoke, rama live-s2s3 (046b4aa), 2026-12-04"
prioridad: P2
---

## Problema

Con la transcripción continua activa, los subtítulos de los tres clips de la prueba tardaron 18.4 s, 14.4 s y 32.9 s. En la primera etapa, sin trozos de fondo, tardaban entre 0.7 y 4.4 s (prueba de 18 minutos del 2026-12-03).

La compuerta de Whisper (`captions.GATE`) le da prioridad al clip, pero solo frente a los trozos que todavía esperan turno. Un trozo que ya está transcribiendo termina primero. El tamaño del trozo apunta a unos 15 s de Whisper (`LOCK_BUDGET = 15` en `live_transcript.py`), pero el factor de tiempo real medido osciló entre 0.35 y 0.74. El caso de 32.9 s coincidió con carga extra en el PC.

En un PC sin GPU (factor mayor que 1), la espera puede llegar a 60-90 s hasta que la transcripción se pausa por ir más de 300 s atrasada. Con el objetivo de unos 30 clips por hora, ese retraso se suma a cada clip.

## Solución

Sin definir. Opciones a evaluar:

- Medir la espera real en el PC del amigo con la prueba de velocidad.
- Reutilizar las palabras de la transcripción continua también para clips cortados detrás del borde en vivo (etapa de momentos).
- Partir los trozos en piezas más cortas cuando hay clips en cola.
