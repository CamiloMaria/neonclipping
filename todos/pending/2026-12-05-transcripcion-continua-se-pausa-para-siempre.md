---
creado: 2026-12-05
titulo: "Con Whisper lento, la transcripción continua se queda sin turno, se pausa para el resto de la sesión y el buscador cae a modo respaldo"
area: product
origen: "prueba real de 2 horas sobre el directo de La Casa de Alofoke, rama live-s4s5 (de736b5), 2026-12-04"
prioridad: P3
archivos:
  - "live_transcript.py:23 (MAX_LAG = 300: más de 5 min de atraso y se pausa)"
  - "live_transcript.py:305 (la pausa por 'behind' termina el bucle; no vuelve en esa sesión)"
  - "captions.py:101 (WhisperGate: el subtítulo de un clip pasa antes que cualquier trozo en espera)"
  - "app.py:870 (un clip cuyo tramo aún no está transcrito corre Whisper completo sobre el clip)"
---

## Problema

La prueba real se hizo el 2026-12-04 de 20:03 a 22:10. Hubo 5 sesiones con relevo cada 30 min (`NEONCLIPPING_LIVE_AUTO_HOURS=0.5`). En ese PC Whisper corrió en CPU (ver el item de Linux), con un rtf de 0.5 a 1.15.

Resultados:
- **Primera sesión:** bien. Atraso de unos 26 s, 6 ventanas del repaso con IA en `ok` y 19 clips.
- **Segunda sesión:**
  - el atraso creció más o menos 1 min por minuto;
  - pasó de 5 min a las 20:41 y la transcripción quedó "Pausada (atrasada)" los 21 min restantes, con solo 151 s transcritos de 30 min;
  - el buscador pasó a "Modo respaldo: sin transcripción".
- **Sesiones siguientes:** transcribieron 802 s, 471 s y 120 s antes de pausarse.
- **Total:** 61 clips en unas 2 h (~29/h), 31 del repaso con IA y 30 de respaldo (cortes de 30 s cada 2 min).
- **Segunda prueba instrumentada (2026-12-05, sin relevo y sin tope de IA):** el atraso llegó a 119 s a los 16 min, con rtf 1.15. El relevo no es la causa.

Hay dos cosas que se refuerzan entre sí:
1. **Los clips le quitan el turno a la transcripción.** Un clip cuyo tramo todavía no está transcrito corre Whisper completo, y el turno de Whisper le da prioridad sobre los trozos de la transcripción. Los clips de respaldo se cortan de los últimos 2 minutos, que casi nunca están transcritos, así que cada uno compite con la transcripción.
2. **La pausa por atraso es permanente para la sesión.** Aunque la carga baje, no vuelve hasta la siguiente sesión, y la siguiente hereda el modo respaldo.

Beneficiario: quien deja el PC grabando sin mirar, sobre todo en un PC sin GPU o con Whisper en CPU.

## Solución

Sin definir. Investigar primero:
- retomar la transcripción desde el presente (saltando el hueco) en vez de pausarla para siempre;
- que los clips de respaldo esperen o usen palabras ya transcritas en vez de correr Whisper con prioridad;
- en Windows con GPU, que es el uso real, no pasó. Medido el 2026-12-05 de 00:47 a 01:53 en el mismo PC, en una copia nativa de 887f9c0 con las librerías de NVIDIA instaladas:
  - Whisper en `cuda`, con rtf de 0.01 a 0.03;
  - atraso máximo de 10 s, sin pausas, sin modo respaldo y sin ningún problema de salud en 66 min;
  - 2 relevos sin hueco.

  El problema queda para PCs donde Whisper corre en CPU.
