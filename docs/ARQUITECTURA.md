# Arquitectura de Ockham

Estado al 28/11/2026: **escrito y probado de punta a punta en una máquina de desarrollo**: usuarios por invitación,
sesiones con JWT, subida de archivos, y el servicio Ockham con perfil, recetas, trabajos y auditoría. **Falta
probarlo en un servidor real y conectar plataformas de IA**: hoy el servicio sólo corre una receta de prueba en el
propio servidor. Las fuentes van al final.

Diagrama: [`diagramas/ockham-arquitectura.svg`](diagramas/ockham-arquitectura.svg).

## Qué es

- **Navaja** es una app Android que funciona sola: todo ocurre en el teléfono y nada sale de él.
- **Ockham** es un interruptor dentro de Navaja. Encendido, la app puede usar un **servidor** para lo que el teléfono
  no puede hacer solo: procesamiento pesado con IA y guardar capturas.
- El servidor es **estándar y abierto**: cualquiera puede leer qué hace, montarlo igual y comprobar que cumple.

## Los dos principios

1. **No agregar nada que no haga falta.** Es la navaja de Ockham aplicada al diseño. Por eso el servidor reutiliza
   piezas conocidas en vez de reescribirlas, y apaga todo lo que no usa.
2. **Devolver criterios, no sólo resultados.** Cuando los datos admiten varias explicaciones, la respuesta de un
   trabajo trae cuatro partes: el resultado elegido, las alternativas que se consideraron, los supuestos de cada
   una, y por qué ganó la elegida, con los números que lo sostienen. Ockham ayuda a decidir; la decisión es de la
   persona. Una respuesta que muestra sus supuestos se puede auditar; una que sólo da el número, no.

## Piezas

```
 Teléfono                      Servidor (una máquina virtual, todo en Docker)               Plataformas de IA
 ┌───────────────┐   HTTPS    ┌──────────────────────────────────────────────────┐  HTTPS  ┌──────────────┐
 │ Navaja        │   + JWT    │ Caddy ── puerta interna ─┬─ Auth      (Supabase) │         │ Runpod       │
 │  └ interruptor│───────────▶│  (TLS)     (Envoy)       ├─ Storage   (Supabase) │────────▶│ (GPU por     │
 │    Ockham     │            │                          └─ Servicio Ockham      │         │  trabajo)    │
 └───────────────┘            │                               (por programar)    │◀────────│              │
                              │ PostgreSQL (Supabase) · archivos en disco        │ enlaces └──────────────┘
                              │ auditoría · bóveda de llaves (del servicio)      │ de un trabajo
                              └──────────────────────────────────────────────────┘
```

### Qué pone Supabase y qué hay que programar

Ockham se monta sobre **Supabase autoalojado**, que es código abierto (Apache 2.0), fijado en una versión y
recortado a lo que se usa.

| Pieza | De dónde sale | Estado |
|---|---|---|
| Usuarios, invitaciones, JWT y su renovación | Auth de Supabase | Funciona |
| Archivos grandes con subida reanudable | Storage de Supabase | Funciona |
| Base de datos y permisos por usuario | PostgreSQL de Supabase | Funciona |
| HTTPS con certificado que se renueva solo | Caddy | Funciona (falta probarlo con un dominio real) |
| Perfil y capacidades de cada usuario | Servicio Ockham | Funciona |
| Recetas, cola de trabajos, auditoría | Servicio Ockham | Funciona, con el adaptador `local` |
| Plataformas de IA, bóveda de llaves, presupuestos | Servicio Ockham | Por programar |

De los once servicios del Supabase completo arrancan seis, más Caddy. Se apagan la API automática de tablas, los
avisos en vivo, las funciones, el redimensionado de imágenes y el concentrador de conexiones. El detalle está en
[`../despliegue/docker-compose.ockham.yml`](../despliegue/docker-compose.ockham.yml).

El diagrama llama «Kong» a la puerta interna, que era la de versiones anteriores de Supabase; la actual es Envoy.

**El teléfono no consulta tablas.** La API automática de tablas queda apagada: sólo el servicio Ockham toca los
datos de trabajo. Hay una superficie menos expuesta y las reglas viven en un solo lugar.

## El recorrido

1. **Activar.** Se enciende el interruptor en Navaja y se escribe la dirección del servidor.
2. **Entrar.** La primera vez, con el correo y el código de invitación, la persona elige su contraseña. Después
   entra con correo y contraseña.
3. **Credenciales.** El servidor entrega un JWT de acceso que dura 15 minutos y un token de renovación. La app
   guarda el de renovación cifrado con una llave del Keystore de Android.
4. **Perfil.** La app pide el perfil: quién es, su rol, sus límites y la **lista de capacidades** habilitadas.
   Navaja muestra sólo esas. *(Servicio Ockham.)*
5. **Usar una capacidad.** La app sube la captura, pide un trabajo y consulta el estado; el servidor lanza el
   procesamiento, recoge el resultado y lo deja listo para bajar. *(Servicio Ockham.)*

El servidor decide qué puede hacer cada usuario en cada pedido. Lo que la app muestra u oculta es comodidad, no
seguridad.

## Seguridad

### Tres capas que no hay que mezclar

1. **TLS** cifra todo el viaje y garantiza que nadie altere los datos en el camino.
2. **El JWT** va en la cabecera de cada pedido y dice quién llama y con qué permisos. Lo firma el servidor; el
   teléfono sólo lo presenta.
3. **El cuerpo JSON** viaja dentro de TLS, sin firma propia: TLS ya protege su integridad.

Firmar además cada cuerpo con una llave del teléfono serviría para probar después quién pidió qué. Queda para más
adelante.

### Usuarios y sesiones

- **Registro por invitación.** El registro abierto está apagado: en un servidor público, cualquiera que se
  registrara gastaría el presupuesto de GPU del dueño. El administrador crea la invitación en el servidor y le
  entrega a la persona un código de un solo uso. No se manda correo: el servidor no necesita casilla.
- **El problema conocido de JWT** es que vale hasta que vence y no se puede anular antes. Se resuelve con el patrón
  estándar (RFC 9700): acceso corto (15 minutos) y un token de renovación que **cambia en cada uso**. Repetir el
  último se tolera, por si el teléfono perdió la señal antes de guardar el nuevo; usar uno más viejo se rechaza.
  Quitarle el acceso a alguien es borrar su sesión: lo pierde en 15 minutos como máximo.
- **Cada usuario ve sólo lo suyo.** En Storage, cada quien tiene una carpeta con su identificador y las reglas de la
  base de datos impiden tocar la de otro.

### Lo que se publica

- Desde internet se ven sólo los puertos 80 y 443, y de ahí sólo las rutas de Auth y de Storage. Lo demás responde
  404.
- PostgreSQL no se publica. El panel de administración sólo escucha dentro de la máquina y se usa por un túnel SSH.
- **Transporte: HTTPS público con Caddy y Let's Encrypt.** Ningún tercero ve el contenido y funciona con datos
  móviles sin instalar nada. Un túnel de Cloudflare se descartó como diseño base: descifra el tráfico en sus
  servidores y limita cada pedido a 100 MB en el plan gratis.
- **Sin fijar certificados en la app.** Google lo desaconseja en Android, y con un certificado público no hace falta.

### Ataques por saturación

Una máquina sola no frena un ataque grande: lo absorbe el proveedor, y su protección cubre la capa de red, no los
pedidos que parecen legítimos. Lo que sí hace el servidor: todo pedido válido lleva credencial, así que lo demás se
descarta antes de hacer ningún trabajo. Un «modo protegido» (cerrar invitaciones y subidas nuevas cuando los
rechazos pasan de un umbral) es parte del servicio Ockham por diseñar.

### Las llaves de las plataformas de IA

- Viven sólo en el servidor, en una bóveda cifrada cuya llave está fuera de la base de datos.
- Nunca viajan al teléfono ni aparecen en respuestas o registros.
- **Lo que la bóveda protege y lo que no:** protege una copia de respaldo o una base de datos filtrada. No protege
  contra quien toma el servidor entero, porque la llave está en el mismo disco.

### Lo que hay que decir sin rodeos

- **La plataforma de IA ve las capturas sin cifrar**, y la auditoría termina en su puerta. Ockham permite auditar
  el servidor propio, no a Runpod.
- **Las capturas están sin cifrar en el disco del servidor.** Quien toma la máquina las ve. Se reduce con retención
  corta; no se elimina.
- **Un teléfono robado y desbloqueado** puede pedir trabajos y borrar hasta que se le quite el acceso. Lo limitan
  el presupuesto, definido en el servidor, y una papelera para lo borrado.

## El servicio Ockham

Un contenedor más, escrito en Python ([`../servicio/`](../servicio/)). Comprueba el JWT que emitió Auth con sus
llaves públicas, sin conocer ningún secreto de firma, y es el único que toca los datos de trabajo. Lo que sigue
describe el diseño completo; de él están hechos el perfil, las recetas, la cola con el adaptador `local`, la
recuperación al arrancar y la auditoría. Lo que toca a plataformas de IA está por hacer.

### Recetas

Una **receta** es un archivo en el servidor que describe un trabajo: nombre, qué entradas pide y qué parámetros
acepta (con su esquema), qué adaptador la ejecuta, qué archivos de salida produce y sus límites de tiempo y
presupuesto. Dos reglas:

1. **Las recetas sólo se cambian en el servidor.** La API que mira a internet no puede crearlas ni modificarlas: un
   teléfono elige una receta, no manda código.
2. **Los parámetros se validan** contra el esquema antes de aceptar el trabajo, y nunca se pegan dentro de una
   dirección ni de una cabecera.

Las capacidades del perfil de un usuario son, en la práctica, la lista de recetas que puede usar y con qué límites.

### Adaptadores

Los que mandan el trabajo a otra máquina cumplen la misma interfaz: `enviar → id`, `consultar(id)`, `cancelar(id)`.
`local` corre el trabajo dentro del propio servidor.

| Adaptador | Para qué |
|---|---|
| `local` | Tareas livianas en el propio servidor. Sirve para probar todo sin GPU ni gasto. |
| `runpod-serverless` | El caso principal: GPU que arranca desde cero y se cobra por segundo. |
| `webhook` (después) | n8n, Node-RED o cualquier servicio HTTP: dirección fija en la receta, sin redirecciones. |

Lo que la documentación de Runpod obliga a tener en cuenta:

- Reintentar un envío puede crear **un segundo trabajo cobrado**, y no hay llave de idempotencia.
- El tiempo máximo de ejecución es de 10 minutos por omisión: la receta tiene que mandar el suyo.
- El resultado que guarda Runpod se borra a los 30 minutos y el pedido admite pocos MB: los archivos nunca viajan
  dentro del pedido.
- Se puede crear una llave restringida a un solo *endpoint*.

### Cómo viajan los archivos al pod

El servicio le pasa al pod **enlaces de un solo trabajo**: uno para bajar la entrada y uno por cada salida que la
receta declara. Es la parte más delicada, porque es una vía de escritura abierta a internet:

- valen sólo para ese trabajo y dejan de valer cuando termina;
- el nombre del archivo lo pone el servidor, tomado de la receta;
- cada salida tiene tamaño máximo y se completa una sola vez.

**Los enlaces los emite el propio servicio**, no Storage: los enlaces de subida firmados de Storage vencen a los
60 segundos en la versión autoalojada y no permiten limitar el tamaño por receta. Son
`/ockham/v1/enlaces/<secreto>/entrada/<n>` y `/ockham/v1/enlaces/<secreto>/salida/<nombre>`. El secreto se genera
al azar para cada trabajo, en la base queda sólo su huella, no se escribe en los registros y se borra al terminar
el trabajo. La máquina que procesa no recibe ninguna llave: ni la de Storage ni la de un usuario.

El contrato con esa máquina (qué recibe y qué devuelve) está en
[`../plataformas/runpod/README.md`](../plataformas/runpod/README.md).

### Estados de un trabajo

`queued` (aceptado) → `submitting` (enviándose a la plataforma) → `starting` (la plataforma lo tiene; cola o
arranque en frío) → `running` → `collecting` (se comprueban los archivos que subió) → `succeeded`, `failed`,
`cancelled` o `timed_out`. `cancelling` mientras la plataforma confirma una cancelación.

### Cuando algo se cae

- **Antes de llamar a la plataforma** se anota el trabajo como `submitting`. Si el servidor se cae entre mandar el
  pedido y leer la respuesta, al volver **no lo reenvía**: lo marca como fallido con causa desconocida. Es la única
  forma de no pagar dos veces.
- **Al arrancar**, el servicio repasa todos los trabajos no terminados y consulta su estado en la plataforma.
  Probado: reiniciar el servicio con un trabajo corriendo no lo pierde ni lo envía de nuevo.
- **Si el teléfono pierde un resultado**, lo vuelve a bajar: el servidor lo conserva hasta que venza la retención.

### Auditoría

Cada acción agrega una línea a un registro que sólo crece: quién, qué receta, con qué parámetros, el hash de la
entrada y de la salida, a qué plataforma se mandó, cuánto tardó y cuántos segundos de GPU usó. Borrar un trabajo
borra sus archivos, no su línea, que sólo guarda hashes.

## En el teléfono

- Un módulo `ockham/` dentro de Navaja, con su núcleo probado sin Android, como el resto de la app.
- Navaja ya declara el permiso de internet: el interruptor no agrega permisos.
- **Subidas:** el protocolo de Storage es tus 1.0, que usa el método `PATCH`. El cliente HTTP de la plataforma
  (`HttpsURLConnection`) no lo acepta; se resuelve con la cabecera `X-HTTP-Method-Override`, si Storage la admite,
  o sumando la librería OkHttp. Se decide al programarlo, probando contra el servidor.
- Las subidas largas van en un servicio en primer plano con notificación.

## Etapas

| Etapa | Qué | Estado |
|---|---|---|
| 1 | Base: despliegue repetible, usuarios por invitación, sesiones, archivos. | Escrita y probada en una máquina de desarrollo. Falta un servidor real. |
| 2 | Navaja: interruptor, entrar con invitación, subir una captura. | Por hacer |
| 3 | Servicio Ockham con el adaptador `local`: perfil, recetas, cola, auditoría. Sin GPU ni gasto. | Hecho y probado en una máquina de desarrollo |
| 4 | Adaptador `runpod-serverless`, presupuesto de GPU por usuario, enlaces de un trabajo, cancelación. | Hecho. Probado contra un Runpod simulado y, con la receta `eco-gpu`, contra Runpod real (trabajo completo y cancelación). La llave vive en el `.env` del servidor (sin bóveda aparte). |
| 5 | Lo que el uso pida: correo, avisos al teléfono, adaptador `webhook`, modo protegido. | Por hacer |

## Decisiones

**Tomadas**

- Una sola app (Navaja) con un interruptor; no dos apps.
- Docker en una máquina virtual; ni Kubernetes ni servidor dedicado.
- Sobre Supabase autoalojado, recortado. Varios usuarios. Registro por invitación.
- JWT de 15 minutos con renovación rotativa.
- Repositorio propio y público para el servidor, separado de Navaja.
- Licencia AGPL 3.0: quien ofrezca una versión modificada como servicio tiene que publicar sus cambios.
- El servicio Ockham se escribe en Python. Se evaluaron Go y Rust: Go era la alternativa técnica más ajustada y Rust
  queda como opción para más adelante, si el servidor llega a hacer cálculo pesado propio.

**Abiertas**

1. Cuánto se conservan las capturas y los resultados.
2. Con qué proveedor manda correos el servidor (invitaciones, contraseña olvidada).
3. Si los archivos se guardan en el disco de la máquina o en un depósito de objetos compatible con S3.

## Cómo se llegó a este diseño

1. **n8n como servidor.** Se descartó como puerta de entrada: su licencia limita la distribución, corta los pedidos
   de más de 16 MiB, los proxies cortan los trabajos largos y tiene un solo secreto compartido. Quedaron sus ideas
   (una dirección por flujo, asíncrono por omisión, registro de cada ejecución) y la posibilidad de conectarlo
   detrás, como adaptador.
2. **Servidor propio completo**, con cuatro adaptadores, llaves por teléfono y certificados propios.
3. **Revisión adversaria independiente.** Encontró que se podía pagar dos veces un trabajo, que había dos caminos
   contradictorios para los resultados, que el enlace de subida del pod no tenía control y que el cliente HTTP de
   Android no acepta el método de las subidas. Se corrigió y se quitó lo que sobraba.
4. **Varios usuarios.** El diseño de un solo dueño dejó de alcanzar: hacían falta cuentas, sesiones y datos
   separados.
5. **Sobre Supabase.** Programar usuarios, JWT y subidas reanudables era repetir lo que Supabase ya hace y mantiene.
   Un despliegue anterior del autor había chocado con los certificados, las claves de ejemplo y los puertos
   abiertos; la versión actual de Supabase autoalojado ya trae la generación de claves, versiones fijables y una
   puerta interna más liviana, y Caddy resuelve los certificados.
6. **Prueba real.** El instalador se corrió en una máquina de desarrollo y se comprobó de punta a punta. La prueba
   corrigió una suposición: Auth tolera que se repita el último token de renovación, y rechaza uno más viejo.

## Fuentes

Supabase autoalojado
- https://supabase.com/docs/guides/self-hosting/docker
- https://supabase.com/docs/guides/self-hosting/self-hosted-proxy-https
- https://supabase.com/docs/guides/self-hosting/self-hosted-auth-keys
- https://github.com/supabase/supabase/tree/master/docker
- https://github.com/supabase/auth

n8n y parecidos
- https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook/
- https://docs.n8n.io/hosting/scaling/binary-data/
- https://github.com/n8n-io/n8n/blob/master/LICENSE.md
- https://www.windmill.dev/docs/core_concepts/webhooks

Plataformas de IA
- https://docs.runpod.io/serverless/endpoints/send-requests
- https://docs.runpod.io/serverless/endpoints/job-states
- https://docs.runpod.io/serverless/endpoints/endpoint-configurations
- https://docs.runpod.io/get-started/api-keys

Seguridad
- https://www.rfc-editor.org/rfc/rfc7519 (JWT)
- https://www.rfc-editor.org/rfc/rfc8725.html (buenas prácticas de JWT)
- https://www.rfc-editor.org/rfc/rfc9700.html (rotación de tokens de renovación)
- https://developer.android.com/privacy-and-security/security-ssl
- https://developer.android.com/privacy-and-security/keystore
- https://caddyserver.com/docs/automatic-https
- https://docs.docker.com/engine/network/packet-filtering-firewalls
- https://developers.cloudflare.com/workers/platform/limits

Subidas
- https://tus.io/protocols/resumable-upload
- https://developer.android.com/develop/background-work/background-tasks/uidt
