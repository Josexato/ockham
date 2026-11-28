# Desplegar Ockham

Levanta un servidor Ockham en una máquina nueva. Al terminar hay usuarios por invitación, sesiones con JWT, subida
de archivos grandes y el **servicio Ockham** (perfil, recetas y trabajos), todo detrás de HTTPS. Por ahora el
servicio sólo trae una receta de prueba, que corre en el propio servidor: todavía no habla con plataformas de IA.

Probado de punta a punta con Supabase autoalojado `self-hosted/v0.8.5`: en una máquina de desarrollo, instalando
desde cero, y en un servidor real con dominio y certificado públicos (Ubuntu 24.04, 4 GB). El `cloud-init.yml`
todavía no se probó: ese servidor se instaló corriendo `instalar.sh` a mano.

## Qué hace falta

- Una máquina virtual con **Ubuntu 24.04**, 2 núcleos y **4 GB de memoria**. En la prueba, los siete contenedores
  usaron unos 650 MB en reposo; los 4 GB dejan margen para la base de datos y para el servicio Ockham.
- Un dominio (o subdominio) que puedas apuntar a la máquina.
- Tu llave SSH **pública**.

## Pasos

1. **Crear la máquina** en el proveedor, con Ubuntu 24.04. En el campo de *user data* o *cloud-init* pegar
   [`cloud-init.yml`](cloud-init.yml) después de cambiar las dos líneas marcadas con `CAMBIAR`: tu llave pública y
   el dominio.
2. **Apuntar el dominio** a la dirección de la máquina (un registro `A`). Caddy pide el certificado al arrancar y
   reintenta solo, así que no importa si el dominio tarda unos minutos en propagarse.
3. **Poner un firewall del proveedor** que sólo deje entrar los puertos 22, 80 y 443. Es la barrera que cuenta:
   Docker publica sus puertos saltándose el firewall `ufw` de la máquina.
4. **Esperar** unos cinco a diez minutos y entrar: `ssh ockham@TU-DOMINIO`. El avance está en
   `/var/log/ockham-instalar.log`.
5. **Comprobar:**
   ```sh
   sudo sh /opt/ockham/repo/despliegue/verificar.sh TU-DOMINIO
   sudo sh /opt/ockham/repo/despliegue/probar.sh TU-DOMINIO
   ```
   La primera sólo mira. La segunda hace lo que hará un teléfono (invitación, contraseña, entrar, renovar la
   sesión, subir un archivo por partes, pedir un trabajo y bajar su resultado) con un usuario de prueba que borra
   al terminar.
6. **Invitar al primer usuario:**
   ```sh
   sudo sh /opt/ockham/repo/despliegue/invitar.sh correo@ejemplo.com
   ```
   Imprime un código de un solo uso. No se manda ningún correo: hay que hacérselo llegar a la persona.

Sin cloud-init también se puede: en una máquina Ubuntu 24.04 ya creada, como root,
`git clone https://github.com/Josexato/ockham /opt/ockham/repo` y `sh /opt/ockham/repo/despliegue/instalar.sh TU-DOMINIO`.

## Qué queda corriendo

| Contenedor | Qué hace | Se ve desde internet |
|---|---|---|
| `ockham-caddy` | Única entrada. HTTPS con certificado que se renueva solo. | Sí: puertos 80 y 443 |
| `supabase-envoy` | Puerta interna que reparte los pedidos. | No |
| `supabase-auth` | Usuarios, invitaciones, JWT y renovación. | Sólo `/auth/v1/*`, a través de Caddy |
| `supabase-storage` | Archivos, con subida reanudable. | Sólo `/storage/v1/*`, a través de Caddy |
| `ockham-servicio` | Perfil, recetas, trabajos y auditoría. | Sólo `/ockham/v1/*`, a través de Caddy |
| `supabase-db` | PostgreSQL. | No |
| `supabase-studio`, `supabase-meta` | Panel para ver usuarios y tablas. | No: sólo en `127.0.0.1:3000` |

Apagados respecto del Supabase completo: la API automática de tablas, los avisos en vivo, las funciones, el
redimensionado de imágenes y el concentrador de conexiones (que era el que publicaba PostgreSQL hacia afuera).
El detalle y el porqué de cada uno están en [`docker-compose.ockham.yml`](docker-compose.ockham.yml).

## Cómo quedó configurado

- **Registro cerrado.** Nadie puede crearse una cuenta; sólo entra quien recibió una invitación.
- **Contraseñas** de 12 caracteres o más.
- **Credencial de acceso (JWT)** de 15 minutos. Se renueva con un token que cambia en cada uso. Repetir el último
  usado se tolera (un teléfono que perdió la señal antes de guardar el nuevo); uno más viejo se rechaza.
- **Archivos** de hasta 2 GB, en un depósito privado donde cada usuario sólo ve su carpeta
  ([`sql/2_con_todo_arriba/capturas.sql`](sql/2_con_todo_arriba/capturas.sql)).
- **El servicio Ockham** entra a la base de datos con un usuario propio que sólo ve su esquema, y a la auditoría
  sólo le puede agregar líneas. La imagen se arma en la propia máquina, a partir del código de este repositorio.
- **Claves** generadas al azar en la máquina con los programas oficiales de Supabase. Están en
  `/opt/ockham/supabase/.env`, que sólo root puede leer. No están en este repositorio ni deben pegarse en un chat.

## Después de instalar a mano en una máquina que ya existía

El `cloud-init.yml` deja la máquina sin acceso de root por SSH. Si se instaló a mano, eso queda como estaba. Para
cerrarlo: comprobar primero, **desde otra terminal**, que se entra con el usuario normal y que `sudo` funciona; recién
entonces poner `PermitRootLogin no` en `/etc/ssh/sshd_config` y recargar SSH. El instalador no lo hace solo, porque
equivocarse deja a todos fuera de la máquina.

## Mantenimiento

- **Panel de administración:** desde tu computadora, `ssh -L 3000:127.0.0.1:3000 ockham@TU-DOMINIO`, y abrir
  `http://localhost:3000`.
- **Respaldo:** copiar fuera de la máquina `/opt/ockham/supabase/.env` y `/opt/ockham/supabase/volumes`. Sin el
  `.env` los datos no se pueden recuperar.
- **Volver a aplicar la configuración** (después de un `git pull` en `/opt/ockham/repo`): correr otra vez
  `instalar.sh`. No regenera las claves.
- **Actualizar Supabase:** es una decisión, no un automatismo. Leer el `CHANGELOG.md` de la versión nueva, cambiar
  `SUPABASE_REF` en `instalar.sh`, probar en una máquina aparte con `probar.sh` y recién entonces usar el
  `update.sh` de Supabase en el servidor.
- **Después de reiniciar la máquina** los contenedores vuelven solos y tardan alrededor de un minuto en quedar
  sanos. `verificar.sh` los espera hasta dos minutos antes de juzgar.
- **Parar o arrancar:** `cd /opt/ockham/supabase && sudo sh run.sh stop` (o `start`).

## Conectar Runpod

1. En Runpod, crear el endpoint (para probar: la imagen de `plataformas/runpod/eco`, que no necesita GPU) y una
   llave de API **restringida a los endpoints de Ockham**.
2. En el servidor, cargar la llave. Se escribe en la terminal y no se muestra; no va en ningún chat:
   `sudo sh despliegue/runpod.sh llave`
3. Decir qué endpoint ejecuta cada receta: `sudo sh despliegue/runpod.sh endpoint eco-gpu <id del endpoint>`
4. Habilitarle la receta a quien la vaya a usar: `sudo sh despliegue/habilitar.sh correo@ejemplo.com eco-gpu`
5. Probar el camino completo (gasta unos segundos de cómputo):
   `sudo OCKHAM_PROBAR_RUNPOD=1 sh despliegue/probar.sh TU-DOMINIO`

`sh despliegue/runpod.sh ver` muestra qué hay configurado, nunca la llave.
`sh despliegue/habilitar.sh correo --gpu 3600` cambia el presupuesto diario de GPU de una persona.

## Lo que este despliegue no hace todavía

- La receta `video2mesh` está escrita pero su endpoint no existe todavía en Runpod: ver
  [`../plataformas/runpod/README.md`](../plataformas/runpod/README.md). Conviene probar antes con `eco-gpu`.
- No manda correos: las invitaciones y el cambio de contraseña olvidada se resuelven por el administrador.
- No hace respaldos automáticos.
- No limita la cantidad de pedidos por minuto; contra un ataque grande, la protección es la del proveedor.
