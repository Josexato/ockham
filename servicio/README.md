# El servicio Ockham

Lo que Supabase no trae: el perfil de cada usuario, las recetas, la cola de trabajos y la auditoría. Está escrito en
Python y corre como un contenedor más del servidor.

## Cómo está armado

| Archivo | Qué hace |
|---|---|
| `ockham/app.py` | La API. Todo cuelga de `/ockham/v1`. |
| `ockham/identidad.py` | Comprueba el JWT de cada pedido contra las llaves públicas de Auth. Sólo acepta ES256. |
| `ockham/perfiles.py` | Rol, límites y recetas habilitadas de cada usuario. |
| `ockham/recetas.py` | Lee las recetas del servidor y comprueba los parámetros contra su esquema. |
| `ockham/trabajos.py` | Anota los pedidos, los ejecuta de a uno y registra cada paso en la auditoría. |
| `ockham/archivos.py` | Lee entradas y escribe salidas en Storage, siempre dentro de la carpeta del usuario. |
| `ockham/veredicto.py` | La forma del resultado: lo elegido, el porqué, los supuestos y las alternativas. |
| `ockham/adaptadores/local.py` | Tareas que corren en el propio servidor. |
| `recetas/` | Las recetas. Hoy hay una, `eco`, para probar el camino completo sin gastar nada. |

El protocolo que publica está en [`../protocolo/openapi.json`](../protocolo/openapi.json).

## Reglas que el código sostiene

- **Un teléfono no manda código.** Elige una receta por su nombre; una receta `local` nombra una función de
  `adaptadores/local.py`, y no hay otra forma de ejecutar algo.
- **Los parámetros se comprueban** contra el esquema de la receta antes de aceptar el trabajo.
- **Las entradas** tienen que estar en la carpeta de quien pide; **las salidas** son sólo las que la receta declara,
  con el nombre que pone el servidor.
- **Repetir un pedido no lo duplica:** el identificador del trabajo lo pone la app.
- **Tras un reinicio**, lo que quedó a medias se marca como fallido y no se vuelve a lanzar solo.
- **La auditoría sólo crece:** el usuario de base de datos del servicio no puede cambiarla ni borrarla.

## Comprobar un cambio

```sh
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/ruff format .      # acomoda el formato (nadie toca el indentado a mano)
.venv/bin/ruff check .       # errores comunes y de seguridad
.venv/bin/mypy ockham        # tipos, en modo estricto
.venv/bin/pytest             # pruebas
```

Si cambió la API, `python exportar_protocolo.py ../protocolo/openapi.json` y revisar la diferencia: una prueba falla
si el protocolo guardado no coincide con el código.

La prueba de punta a punta, contra un servidor levantado, es [`../despliegue/probar.sh`](../despliegue/probar.sh).

## Agregar una receta

1. Escribir `recetas/<nombre>.json` con su título, el esquema de sus parámetros, cuántas entradas pide, qué
   archivos produce y su tiempo máximo. En cada parámetro, `title` es el nombre que la app muestra en el
   formulario y `description` la explicación debajo.
2. Si es `local`, agregar su función en `adaptadores/local.py` y anotarla en `FUNCIONES`.
   Si es `runpod-serverless`, armar la imagen del endpoint con `plataformas/runpod/ockham_pod.py` (ver
   [`../plataformas/runpod/README.md`](../plataformas/runpod/README.md)). El identificador del endpoint no va en la
   receta: es de cada instalación y se carga con `despliegue/runpod.sh endpoint <receta> <id>`.
3. Volver a correr `despliegue/instalar.sh`: arma la imagen de nuevo con la receta adentro.

`"para_todos": true` la abre a cualquier usuario del servidor. Sin eso, hay que habilitársela a cada uno con
`despliegue/habilitar.sh correo <receta>`. Las recetas que gastan GPU no deberían ser para todos.

Una receta de Runpod **no se ofrece** mientras el servidor no tenga la llave y el endpoint de esa receta.

## Trabajos en una plataforma

- Un trabajo se envía **una sola vez**. Si el envío falla o el servidor se cae justo en ese momento, queda como
  fallido y lo dice: no se reintenta solo, porque Runpod podría cobrarlo dos veces.
- El servicio consulta el estado cada 3 segundos. Si se reinicia, retoma los trabajos que ya estaban en la
  plataforma.
- Cancelar un trabajo que corre le pide a la plataforma que lo detenga.
- Cada usuario tiene un presupuesto de segundos de GPU por día (`segundos_gpu_dia`, 1800 por omisión). Se descuenta
  lo que la plataforma informa; el control es al pedir: quien ya gastó su presupuesto no puede pedir otro trabajo.
- `OCKHAM_TRABAJOS_A_LA_VEZ` (4 por omisión) limita cuántos corren al mismo tiempo.
