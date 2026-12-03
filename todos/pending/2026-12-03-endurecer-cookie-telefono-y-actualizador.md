---
creado: 2026-12-03
titulo: "La cookie del teléfono y el actualizador tienen protecciones débiles"
area: product
origen: "auditoría de seguridad del plan de clips en vivo, 2026-12-03 (hallazgos menores agrupados)"
prioridad: P3
archivos:
  - "phone.py:133 (cookie HttpOnly, SameSite=Lax, 30 días, igual hasta cambiar el PIN)"
  - "phone.py:122 (bloqueo tras 5 intentos contado por dirección IP)"
  - "updater.py:17 (descarga el zip de refs/heads/main, sin hash ni firma)"
  - "updater.py:108 (pip install sin versiones fijas)"
  - "live_session.py:43 (acepta cualquier URL http(s) que contenga \"youtu\" y un id de 11 caracteres)"
---

## Problema

Hallazgos menores de la auditoría de seguridad, agrupados:

- La cookie del teléfono dura 30 días, no puede ser Secure en http y no cambia hasta generar un PIN nuevo. Quien la capture en el Wi-Fi
  puede usar la bandeja ese tiempo.
- El bloqueo por PIN equivocado cuenta por dirección IP, así que alguien que cambie de IP en la red tiene más intentos.
- El actualizador descarga el zip de la rama main sin comprobar hash ni firma; el commit que revisa y el zip que baja pueden ser distintos;
  `pip install` no fija versiones. La confianza depende de la cuenta de GitHub del fork.
- La comprobación de URL de YouTube acepta cualquier host que contenga "youtu", así que un teléfono con PIN puede hacer que streamlink
  pida una URL de otro sitio.

Beneficiario: Camilo y su amigo.

## Solución

Sin definir. Ideas de la auditoría: descargar el zip por id de commit (la forma exacta de la URL no está verificada), activar 2FA y
protección de rama en el fork, acortar la vida de la cookie o rotarla, y validar el host de YouTube con una lista exacta.
