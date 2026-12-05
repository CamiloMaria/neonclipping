---
creado: 2026-12-05
titulo: "En Linux, Whisper corre en CPU aunque haya GPU NVIDIA y las librerías de CUDA estén instaladas"
area: product
origen: "prueba real sobre el directo de La Casa de Alofoke en WSL, rama live-s4s5, 2026-12-05"
prioridad: P3
archivos:
  - "captions.py:24 (_load: solo agrega la carpeta Lib/site-packages/nvidia/*/bin, que es la de Windows)"
---

## Problema

En WSL con una RTX 4060, `ctranslate2.get_cuda_device_count()` devuelve 1, y el entorno tiene instalados `nvidia_cublas_cu12` y `nvidia_cudnn_cu12`. Aun así, cargar el modelo en `cuda` falla con `Library libcublas.so.12 is not found or cannot be loaded`.

`_load` cae a CPU int8 sin avisar. Con un directo, la app usó unos 480 a 980 % de CPU y la transcripción continua se atrasó (ver el item de la pausa de la transcripción).

En Linux los `.so` de esas ruedas están en `site-packages/nvidia/*/lib`, y nadie los pone en la ruta del cargador. El código es del proyecto original.

Beneficiario: quien usa la app en Linux o WSL con GPU NVIDIA.

## Solución

Sin definir. Probar a cargar antes `libcublas.so.12` y `libcudnn*.so.9` desde `site-packages/nvidia/*/lib` con `ctypes`. También mostrar en la salud o en el estado del transcriptor si Whisper está en GPU o en CPU.
