---
creado: 2026-12-04
titulo: "En pantallas de 760 px o menos el campo del enlace del video mide 360 px de alto"
area: product
origen: "aceptación del rediseño Pegao, capturas a 390 px, 2026-12-04"
prioridad: P2
archivos:
  - "composer.css:3 (el campo `#url` usa `flex:1 1 360px`)"
  - "style.css:95 (a 760 px o menos `.url-row` pasa a `flex-direction:column`)"
cerrado: 2026-12-04
estado: "completado — en 02b7032 el ancho base de 360 px de `#url` solo aplica desde 761 px (`composer.css:5`) y a 760 px o menos usa `flex:none` (`composer.css:6`); el control create-order de `tests/e2e_ui.py` exige 30 < alto <= 100 px a 390 y 760 px y pasó en b63ceea sobre datos vacíos y con datos"
---

## Problema

En Crear clips, modo Video grabado, a 390 px de ancho el campo "Enlace del video" se dibuja como una caja de 360 px de alto por 348 px de ancho (medido con `getBoundingClientRect`; a 1440 px mide 69 px). La pantalla no desborda, así que las comprobaciones de desborde no lo detectan.

Causa: `composer.css:3` le da al campo `flex-basis: 360px` pensando en una fila. A 760 px o menos `style.css:95` pone `.url-row` en columna, y en una columna el `flex-basis` pasa a ser la altura. Lo introdujo el commit d39b4ee; el estilo anterior no tenía ese `flex-basis`.

Beneficiario: quien usa Pegao desde un celular o una ventana angosta.

## Solución

Sin definir. Probable arreglo: dar el `flex-basis` de 360 px solo cuando la fila es horizontal (por ejemplo dentro de `@media(min-width:761px)`), o poner `flex:none` a `#url` en la regla de columna. Agregar una comprobación de altura máxima del campo a 390 px en `tests/e2e_ui.py`.
