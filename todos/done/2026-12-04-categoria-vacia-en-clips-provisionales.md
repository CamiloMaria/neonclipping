---
creado: 2026-12-04
titulo: "Los clips en vivo que no vienen del repaso con IA quedan sin categoría"
area: product
origen: "revisión final de la rama live-s4s5, 2026-12-04"
prioridad: P2
cerrado: 2026-12-05
estado: "completado — la bandeja muestra la pestaña Sin categoría tras las cinco categorías y la cuenta aparte (`tests/test_live_inbox.py` test_category_filter_counts_and_none_tab); Regenerar texto le pone categoría al clip (`tests/test_live_settings.py` test_regenerate_rewrites_record_text); 750 pruebas OK en d1d4612 de live-s6"
---

## Problema

Solo el repaso con IA (whole-pass) asigna categoría. Los clips de respaldo, temporizador, palabra clave, pico de chat, pagos y "Clip now" se guardan con `category` NULL hasta que el juez les pone título. Si el juez no corre (tope diario de IA alcanzado, sin proveedor, falla), se quedan así.

La bandeja de entrada (etapa S6) agrupa y filtra por categoría. Si no trata NULL como "sin categoría", esos clips desaparecen de los filtros. Beneficiario: Camilo, que revisa los clips desde la bandeja.

## Solución

Decisión tomada el 2026-12-04: la etapa S6 decide. Puede mostrar "Sin categoría", o puede asignar una categoría por origen (por ejemplo, palabra clave → la de esa palabra).

## Depende de

El plan de la bandeja de entrada (S6).
