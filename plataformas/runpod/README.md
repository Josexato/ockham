# El lado de Runpod

Lo que corre dentro de un endpoint de Runpod para atender un trabajo de Ockham.

## El contrato

Ockham manda a `POST /v2/<endpoint>/run` este `input`:

```json
{
  "ockham": 1,
  "trabajo": "<identificador del trabajo>",
  "parametros": { "…": "lo que eligió el usuario, ya comprobado contra el esquema de la receta" },
  "entradas": [ { "nombre": "captura.zip", "url": "https://…/enlaces/<secreto>/entrada/0", "bytes": 1234 } ],
  "salidas":  [ { "nombre": "modelo.glb", "url": "https://…/enlaces/<secreto>/salida/modelo.glb", "bytes_max": 536870912 } ]
}
```

El endpoint tiene que:

1. Bajar cada entrada con `GET` a su `url`.
2. Hacer su trabajo.
3. Subir **cada** salida con `PUT` a su `url` (el cuerpo es el archivo). Sólo las que vienen en la lista, una vez
   cada una y sin pasar de `bytes_max`.
4. Devolver el veredicto:

```json
{ "veredicto": { "elegido": { }, "porque": "…", "supuestos": ["…"], "alternativas": [ { } ] } }
```

Reglas:

- Los archivos **no** viajan dentro del pedido ni de la respuesta de Runpod: sólo por los enlaces.
- Los enlaces valen para ese trabajo y mueren cuando termina. El endpoint no recibe ninguna llave.
- Si falta una salida, Ockham da el trabajo por fallido aunque Runpod diga que terminó bien.
- Si el veredicto no trae `elegido` y `porque`, Ockham lo guarda diciendo que el trabajo no explicó su resultado.
- Ockham manda siempre el tiempo máximo de la receta (`policy.executionTimeout`).

## Cómo se escribe un endpoint

`ockham_pod.py` hace los pasos 1 y 3. Sólo usa la biblioteca estándar de Python.

```python
import runpod
import ockham_pod


def mi_trabajo(parametros, entradas, carpeta_de_salidas):
    # entradas: rutas de los archivos ya bajados. Escribir cada salida en carpeta_de_salidas / "<nombre>".
    return {"elegido": {...}, "porque": "...", "supuestos": [...], "alternativas": [...]}


runpod.serverless.start({"handler": lambda evento: ockham_pod.atender(evento, mi_trabajo)})
```

Si el trabajo no se puede hacer por algo que el usuario puede corregir (un video que no sirve, un recorte vacío),
lanzar `ockham_pod.Rechazo("…")`: ese texto llega a la app. Cualquier otro error queda sólo en el registro del
servidor y la app ve un mensaje genérico.

## El endpoint `video2mesh`

De un video alrededor de un objeto, una malla 3D. Envuelve el programa `video2mesh` tal como viene en la imagen
`ghcr.io/josexato/video2mesh:0.1.3`: lo llama con los parámetros de la receta y entrega `malla.glb`, `malla.ply` y
`registro.txt` (todo lo que el programa escribió: fotogramas ubicados, nitidez, avisos).

```sh
cd plataformas/runpod
docker build -f video2mesh/Dockerfile -t ghcr.io/josexato/video2mesh-ockham:0.1.3-1 .
docker push ghcr.io/josexato/video2mesh-ockham:0.1.3-1
```

**El paquete nace público** y lleva todo video2mesh: pasarlo a privado en GitHub apenas se publica (Packages →
`ockham-video2mesh` → Package settings → Change visibility).

En Runpod: endpoint serverless con esa imagen, la credencial de registro que ya existe para GHCR, una GPU de 24 GB
y **tiempo máximo de ejecución de al menos 60 minutos**. En el servidor:
`sudo sh despliegue/runpod.sh endpoint video2mesh <id>`.

Lo que hay que saber:

- Un video típico tarda unos 25 minutos de GPU. El presupuesto por omisión (1800 s por día) alcanza para un
  trabajo: para más, `sudo sh despliegue/habilitar.sh correo --gpu 7200`.
- El veredicto no trae una medida de calidad, porque `video2mesh` no la entrega: remite a `registro.txt` y copia
  los avisos del proceso entre los supuestos.
- La imagen se arma con el flujo de GitHub Actions (probado). **Sin probar:** el handler corriendo en Runpod. La
  lógica se probó con un `video2mesh` de mentira: argumentos, salidas, avisos y errores.

## El endpoint de prueba: `eco`

Baja el archivo, calcula su huella y entrega un informe. Sirve para comprobar el camino completo contra Runpod real
antes de gastar en un trabajo caro. No necesita GPU.

La imagen se arma y se publica sola desde GitHub: **Actions → «Imagen para Runpod» → Run workflow**, con
`endpoint: eco`. Queda en `ghcr.io/<dueño>/ockham-eco:<etiqueta>`. El mismo flujo sirve para `video2mesh`, si el
paquete de su imagen base le da acceso a este repositorio.

A mano, con Docker:

```sh
cd plataformas/runpod
docker build -f eco/Dockerfile -t USUARIO/ockham-eco:1 .
docker push USUARIO/ockham-eco:1
```

Después: crear en Runpod un endpoint serverless con esa imagen y seguir «Conectar Runpod» en
[`../../despliegue/README.md`](../../despliegue/README.md).

**Probado en Runpod real** (endpoint serverless de CPU, imagen publicada por el flujo de GitHub Actions): trabajo
completo, descarga del resultado y cancelación, con `OCKHAM_PROBAR_RUNPOD=1 sh despliegue/probar.sh`. El mismo
código también corre contra un Runpod simulado (`servicio/pruebas/runpod_simulado.py`).

Al crear el endpoint en Runpod hay que elegir la opción de imagen de Docker (no la de repositorio de GitHub) y el
tipo «Queue». Lo que pide `runpod.sh endpoint` es el identificador del endpoint, no su nombre.
