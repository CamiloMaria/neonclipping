---
creado: 2026-12-04
titulo: "Los subtítulos de un clip que cruza una reconexión del directo pueden quedar corridos"
area: product
origen: "medición durante el plan de la segunda etapa de clips en vivo, 2026-12-03, y revisión de la rama live-s2s3, 2026-12-04"
prioridad: P3
---

## Problema

Hay dos casos, según cuánto dura el corte en la grabación.

**Hueco de menos de 10 s.** Cuando el directo se corta y streamlink reconecta, la grabación `.ts` queda con un salto en las marcas de tiempo. El audio de un clip se extrae en `captions.transcribe` sin `aresample=async=1:first_pts=0`. Medido con un hueco de unos 8.6 s: una ventana de 20 s salió como 11.5 s de audio, con el segundo tono adelantado. Las palabras que vienen después del hueco quedan antes de tiempo respecto al video del clip.

**Hueco de más de 10 s.** El corte del clip en `live_clip` pierde el hueco, porque ffmpeg usa su umbral `dts_delta_threshold` de 10 s por defecto. La transcripción continua (`live_transcript.extract_audio`, 8c5e9bb) sí conserva el hueco. Por eso, desde 1091bd5 un clip solo reutiliza esas palabras si su corte conservó la ventana completa (`real >= dur - 1`). El clip se subtitula a sí mismo y queda alineado consigo mismo.

Así que el problema real es el primer caso. Esa extracción la comparten los videos normales (VOD), y no se cambió en esta etapa para no alterarlos.

## Solución

Sin definir. Una opción es aplicar a `captions.transcribe` el mismo `-dts_delta_threshold 86400 ... -af aresample=async=1:first_pts=0` que usa `live_transcript.extract_audio`. Antes hay que comprobarlo con videos normales y con el corte de los clips.
