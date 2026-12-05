---
creado: 2026-12-04
titulo: "Quedan detalles menores sin arreglar en la tercera etapa de clips en vivo"
area: product
origen: "revisiones por tarea y revisión final de la rama live-s4s5 (buscador de momentos, juez, salud, avisos al teléfono, uso de IA, relevo de 3 horas), 2026-12-04"
prioridad: P3
---

## Problema

La rama `live-s4s5` (hasta de736b5) pasó la revisión final después de una ronda de arreglos: 667 pruebas, OK (3 omitidas). Los revisores dejaron aparte estos detalles menores. Ninguno bloquea el merge, pero todos son reales.

**Buscador de momentos (`live_moments.py`)**
- Partes de la lógica se pueden quitar sin que ninguna prueba falle:
  - las tres condiciones de `chat_spike`;
  - el límite `EDGE_TAIL`;
  - el `<=` de `OVERLAP`;
  - la elección de mediana en vez de media.

  Encaja con la calibración, que fijará esos valores.
- Ninguna prueba fuerza dos carreras:
  - la sobrescritura de `held` bajo `_pub_lock`;
  - la del temporizador de respaldo contra su candado.
- Durante el cierre (`drain`) los detectores de chat y pagos se detienen. Solo sigue la búsqueda de palabras clave.
- No tienen prueba:
  - la rama de transcriptor en pausa con candidatos pendientes;
  - el arranque real del hilo con `start()`.
- Con el detector de chat o de pagos encendido y la transcripción apagada, un pico se lanza al instante. Antes esperaba 4 s después del final para dar margen. Solo importa cuando se calibren y enciendan esos detectores.
- `jajaj` (con j final suelta) y `js` dentro de una frase no cuentan como risa. Ver el item de reacciones del chat.
- La elección de la sesión más nueva ordena por `created` con orden estable. Tomar el último de `LIVE` sin ordenar sería exacto aunque el reloj retroceda (por ejemplo, un ajuste de NTP durante un relevo).

**Uso de IA (`llm.py`)**
- La lectura de tokens de una respuesta real de Ollama no tiene prueba. Una prueba manual del revisor dio `(1, 7, 2, False, True)`.

**Avisos al teléfono (`live_health.py`, `alerts.html`)**
- Si `os.replace` falla al guardar el tema, queda un `ntfy-XXXX.tmp` con permisos 0600 que nadie borra.
- No tienen prueba:
  - `ALERTS_LOCK` de `app.py`;
  - que la guarda de `test_phone` nunca llame a ntfy (falta `assert_not_called`, porque `_send` traga el error).
- Si el tema se borra en medio de un envío, se manda `topic: null`. Es inofensivo, pero produce un error HTTP 4xx engañoso.
- `test()` sin tema puede pisar un estado `sending`.
- "Aviso no enviado" se limpia con cualquier aviso entregado, aunque sea de otro tipo. Puede parpadear hasta el siguiente reintento del aviso que falló.
- El tick real de 30 s en la app en marcha no se ejercita en ninguna prueba.
- La app no envía `X-Frame-Options` ni CSP en ninguna página. Esto ya estaba antes. `/alerts` se puede meter en un iframe, pero otro origen no puede leer el tema.

**Almacén (`live_store.py`)**
- Los archivos `live.db.v1.*.part` que deja un SIGKILL a mitad de la copia nunca se limpian.
- En Windows, `os.replace` sobre un `live.db.v1` abierto puede lanzar `PermissionError`. La ventana es estrecha y el error no se captura.
- La copia de seguridad queda con permisos 0600, por `mkstemp`.
- Faltan pruebas:
  - las guardas "la copia lee v1" y "v1 todavía no existe" solo se prueban juntas, nunca cada una sola;
  - el intercambio de `rollback()` no tiene prueba por mutación;
  - la prueba de la actualización repetida no escribe una fila con la versión vieja entre la vuelta atrás y la reapertura, ni comprueba que `live.db.v1` siga siendo v1.
- La regex que salta columnas ya existentes depende del texto exacto `ALTER TABLE clips ADD COLUMN <nombre>`. Si llega una versión 3, conviene una lista de datos.

**Vigilante de creadores (`creators.py`)**
- `watch_once` recorre el estado en memoria sin candado (`creators.py:225`). Esto ya estaba antes. Un `follow()` desde el hilo del relevo puede lanzar "dictionary changed size" y saltarse una pasada; el error se captura en `:253`.
- Ninguna prueba fija el filtro de creadores automáticos en `disk_blocked()`.
- `tests.test_creators_live` falla si `NEONCLIPPING_MIN_FREE_GB` está definida. Conviene fijar `MIN_FREE_GB` en `setUp`.

**Repaso con IA y pruebas**
- La prueba del modo de video cubre una sola forma de petición. No fija el `think: false` de gemma4 ni el margen de 5 s del inicio.
- `tests/test_wholepass.py` mantiene su propia copia de `CATEGORIES`.
- Ninguna prueba fija el segundo exacto de la costura entre trozos de transcripción.
- Faltan detalles de pruebas:
  - nada comprueba que `connectors()` devuelva `frozenset`;
  - la alineación de comentarios en `tests/test_thought.py:50,63` no sigue el estilo del archivo.
- El prefijo de idioma `es` también acepta `est` y `Español`, y no acepta `spanish`. Revisar contra los valores reales de idioma del directo.

**README**
- La frase del gancho no aclara un caso: con modo "título del directo" o "texto propio" pero con título o texto vacío, el gancho queda vacío.

**Prueba real (2026-12-04, unas 2 h sobre el directo, Whisper en CPU)**
- El título provisional se corta a media frase y sin "…". Ejemplos: "Discusión tensa sobre quién merece reconocimiento y las", "El cubano que tú veas hablando esa estupidez en internet,". Los clips de respaldo duran 30 s fijos y empiezan y terminan a media frase, como se esperaba de un corte por tiempo.
- Se comprobó que el aviso "Límite de IA alcanzado" llega al teléfono: con el tope diario en 1, el problema salió en unos 4 s y Camilo confirmó el aviso. La parte de quitar el tope y ver que el problema se limpia no se probó en vivo; solo la cubren las pruebas.
- La prueba en Windows con GPU (2026-12-05, 66 min, a la 1 de la madrugada) dio 12 clips: 11 del repaso con IA y 1 por palabra clave. Las ventanas tuvieron de 71 a 1138 palabras y una salió vacía, porque casi nadie hablaba a esa hora. La cifra de ~30 clips por hora solo se midió en horario de noche temprana (29/h en WSL, 20:03-22:10). Falta medirla en Windows a una hora con más conversación.

