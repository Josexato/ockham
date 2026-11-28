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

## El endpoint de prueba: `eco`

Baja el archivo, calcula su huella y entrega un informe. Sirve para comprobar el camino completo contra Runpod real
antes de gastar en un trabajo caro. No necesita GPU.

```sh
cd plataformas/runpod
docker build -f eco/Dockerfile -t USUARIO/ockham-eco:1 .
docker push USUARIO/ockham-eco:1
```

Después: crear en Runpod un endpoint serverless con esa imagen y seguir «Conectar Runpod» en
[`../../despliegue/README.md`](../../despliegue/README.md).

**Sin probar:** esta imagen no se armó ni se corrió en Runpod. El mismo código (`ockham_pod.py` y `eco.py`) sí se
probó de punta a punta contra un Runpod simulado (`servicio/pruebas/runpod_simulado.py`).
