---
creado: 2026-12-03
titulo: "El teléfono puede borrar clips al instante desde Biblioteca"
area: product
origen: "segunda opinión externa en la revisión CEO del plan de clips en vivo, 2026-12-03; comprobado en el código"
prioridad: P2
archivos:
  - "phone.py:27 (la lista de rutas permitidas al teléfono incluye el prefijo /library completo)"
  - "storage.py:279 (ruta POST /library/delete, borrado permanente)"
---

## Problema

El teléfono, con PIN, puede usar todo lo que empieza por `/library`, incluido `/library/delete`, que borra clips de forma permanente y
también sus versiones anteriores. El plan nuevo pone un "Deshacer" de 10 minutos en la bandeja, pero esta ruta existente sigue borrando
al instante desde el teléfono. Beneficiario: Camilo y su amigo, que revisan desde el teléfono.

## Solución

Sin definir. Lo revisa la auditoría de seguridad del plan de clips en vivo: permisos por método y ruta para el teléfono, y decidir si el
borrado desde Biblioteca en el teléfono pasa por el mismo "Deshacer".
