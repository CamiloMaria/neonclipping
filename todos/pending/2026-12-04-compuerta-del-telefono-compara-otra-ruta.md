---
creado: 2026-12-04
titulo: "La compuerta del teléfono compara una ruta distinta de la que usa el enrutador"
area: product
origen: "revisión de la mezcla de main en el rediseño Pegao, 2026-12-04"
prioridad: P2
archivos:
  - "phone.py:134 (compara `request.url.path` con la lista PUBLIC)"
  - "phone.py:136 (compara `request.url.path` con la lista PHONE)"
  - "app.py:109 (ruta `/fonts/{name}`)"
---

## Problema

La compuerta del teléfono decide con `request.url.path`. Starlette arma esa ruta con `urlsplit`, que quita `\t`, `\r` y `\n`. El enrutador, en cambio, usa la ruta cruda de `scope['path']`. Las dos pueden diferir.

Ejemplo: un cliente de la red local sin PIN pide `GET /fonts/Inter-Regular.woff2%0A`. La compuerta lo deja pasar como fuente pública y llega al manejador de fuentes. Ese manejador responde 404, cuando lo correcto sería el 403 de la compuerta.

Hoy no hay forma de saltarse la compuerta. Ninguna ruta tiene un parámetro donde una ruta de PUBLIC o PHONE tiene texto fijo. Pero una ruta futura con esa forma sí podría saltársela. Beneficiario: el dueño del equipo, que expone la app en la red local.

Otros hechos medidos en la misma revisión:

- FastAPI responde 405 a HEAD en las rutas GET, así que tratar HEAD como GET en la compuerta no abre nada.
- El cliente de pruebas (httpx) resuelve `../` antes de enviar la petición. Las pruebas de recorrido de rutas deben usar formas codificadas como `%2E%2E%2F`.

## Solución

Que la compuerta compare `scope['path']`, o que rechace rutas con caracteres de control. Va con una prueba en `tests/test_phone.py` que envíe `%0A` al final de una ruta pública y espere 403. El cambio es de `phone.py`, que vive en `main`.
