#!/bin/sh
#
# Instala Ockham en una máquina Ubuntu nueva: Supabase autoalojado en una versión fija, recortado a lo que Ockham
# usa, detrás de Caddy con HTTPS. Se puede volver a correr: no regenera las claves de una instalación que ya existe.
#
# Uso (como root):
#   sh despliegue/instalar.sh ockham.ejemplo.com
#
# Antes de correrlo, el dominio tiene que apuntar a esta máquina: Caddy pide el certificado al arrancar.
#
# Ninguna clave está escrita aquí ni en el repositorio: se generan al azar en esta máquina y quedan en
# /opt/ockham/supabase/.env, que sólo root puede leer.
#
# Variables para pruebas (no hacen falta en un servidor):
#   OCKHAM_DIR=/ruta      dónde instalar (por omisión /opt/ockham)
#   OCKHAM_PRUEBA=1       no instala paquetes ni toca el firewall; sirve para probar en una máquina de desarrollo

set -eu

# La versión de Supabase autoalojado contra la que se probó este instalador. Cambiarla es una decisión:
# leer antes docker/CHANGELOG.md de Supabase y volver a correr despliegue/verificar.sh.
SUPABASE_REF="self-hosted/v0.8.5"

DOMINIO="${1:-}"
DIR="${OCKHAM_DIR:-/opt/ockham}"
PRUEBA="${OCKHAM_PRUEBA:-0}"
AQUI="$(cd "$(dirname "$0")" && pwd)"
SB="$DIR/supabase"

paso() { printf '\n[ockham] %s\n' "$1"; }
falla() { printf '[ockham] ERROR: %s\n' "$1" >&2; exit 1; }

[ -n "$DOMINIO" ] || falla "falta el dominio. Uso: sh instalar.sh ockham.ejemplo.com"
case "$DOMINIO" in
    *[!a-z0-9.-]*) falla "el dominio sólo puede llevar minúsculas, números, puntos y guiones: $DOMINIO" ;;
esac
[ "$(id -u)" = "0" ] || falla "hay que correrlo como root"

# Pone VARIABLE=valor en el .env de Supabase, exista ya la línea o no.
poner() {
    if grep -q "^$1=" "$SB/.env"; then
        sed -i "s|^$1=.*\$|$1=$2|" "$SB/.env"
    else
        printf '%s=%s\n' "$1" "$2" >> "$SB/.env"
    fi
}

# ------------------------------------------------------------------ paquetes y protección de la máquina
if [ "$PRUEBA" != "1" ]; then
    paso "Instalando Docker y las herramientas de protección"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -qq -y docker.io docker-compose-v2 git openssl curl ufw fail2ban unattended-upgrades
    systemctl enable --now docker

    paso "Firewall de la máquina: sólo SSH, HTTP y HTTPS"
    # Ojo: Docker publica sus puertos saltándose ufw. Lo que de verdad limita qué se publica es
    # docker-compose.ockham.yml (sólo 80 y 443). ufw protege lo que corre fuera de Docker.
    # Conviene además un Cloud Firewall del proveedor con los mismos tres puertos.
    ufw allow 22/tcp >/dev/null
    ufw allow 80/tcp >/dev/null
    ufw allow 443/tcp >/dev/null
    ufw --force enable >/dev/null
    systemctl enable --now fail2ban >/dev/null 2>&1 || true
fi

command -v docker >/dev/null 2>&1 || falla "no está Docker"
docker compose version >/dev/null 2>&1 || falla "no está el complemento docker compose"

# ------------------------------------------------------------------ Supabase, en su versión fija
if [ ! -f "$SB/docker-compose.yml" ]; then
    paso "Bajando Supabase autoalojado ($SUPABASE_REF)"
    TMP="$(mktemp -d)"
    git clone -q --depth 1 --branch "$SUPABASE_REF" --filter=blob:none --sparse \
        https://github.com/supabase/supabase "$TMP/supabase"
    git -C "$TMP/supabase" sparse-checkout set docker >/dev/null
    mkdir -p "$SB"
    cp -rf "$TMP/supabase/docker/." "$SB/"
    printf 'ref=%s\n' "$SUPABASE_REF" > "$SB/.supabase-version"
    rm -rf "$TMP"
else
    paso "Supabase ya estaba en $SB ($(cat "$SB/.supabase-version" 2>/dev/null || echo 'versión sin anotar')): no se vuelve a bajar"
fi

# ------------------------------------------------------------------ claves, sólo la primera vez
if [ ! -f "$SB/.env" ]; then
    paso "Generando las claves de esta instalación"
    cp "$SB/.env.example" "$SB/.env"
    chmod 600 "$SB/.env"
    # Los dos programas son los oficiales de Supabase: contraseñas y secretos al azar, las llaves JWT firmadas
    # con el secreto nuevo, y el par de llaves asimétricas.
    (cd "$SB" && sh utils/generate-keys.sh --update-env >/dev/null)
    (cd "$SB" && sh utils/add-new-auth-keys.sh --update-env >/dev/null)
    poner DASHBOARD_USERNAME "ockham"
else
    paso "Ya había claves en $SB/.env: se conservan"
fi
chmod 600 "$SB/.env"
# La contraseña del usuario de base de datos del servicio Ockham: se genera una vez y se conserva.
if ! grep -q '^OCKHAM_DB_PASSWORD=' "$SB/.env"; then
    poner OCKHAM_DB_PASSWORD "$(openssl rand -hex 24)"
fi

# ------------------------------------------------------------------ configuración de Ockham
paso "Aplicando la configuración de Ockham para $DOMINIO"
poner SUPABASE_PUBLIC_URL "https://$DOMINIO"
poner API_EXTERNAL_URL "https://$DOMINIO/auth/v1"
poner SITE_URL "https://$DOMINIO"
poner PROXY_DOMAIN "$DOMINIO"
# Registro sólo por invitación: nadie puede crearse una cuenta por su cuenta.
poner DISABLE_SIGNUP "true"
poner ENABLE_EMAIL_SIGNUP "true"
poner ENABLE_PHONE_SIGNUP "false"
poner ENABLE_ANONYMOUS_USERS "false"
# El credencial de acceso dura 15 minutos; se renueva con el token de renovación, que rota en cada uso.
poner JWT_EXPIRY "900"
# La capa de Ockham encima del archivo oficial.
poner COMPOSE_FILE "docker-compose.yml:docker-compose.ockham.yml"

mkdir -p "$SB/ockham"
cp "$AQUI/docker-compose.ockham.yml" "$SB/docker-compose.ockham.yml"
cp "$AQUI/Caddyfile" "$SB/ockham/Caddyfile"
# El código del servicio, para que Docker arme su imagen en esta misma máquina.
rm -rf "$SB/ockham/servicio"
cp -r "$AQUI/../servicio" "$SB/ockham/servicio"
rm -rf "$SB/ockham/servicio/pruebas" "$SB/ockham/servicio"/*.egg-info "$SB/ockham/servicio/.mypy_cache" \
       "$SB/ockham/servicio/.ruff_cache" "$SB/ockham/servicio/.pytest_cache"

# ------------------------------------------------------------------ arranque
paso "Bajando las imágenes y armando la del servicio (la primera vez tarda unos minutos)"
# Si el registro de imágenes no responde (límite de descargas, red caída) se sigue con las imágenes que ya haya
# en la máquina; si falta alguna, el arranque de más abajo falla y lo dice.
(cd "$SB" && docker compose pull -q --ignore-buildable) \
    || echo "[ockham] aviso: no se pudieron bajar las imágenes; se usan las que ya están en la máquina"
# OCKHAM_SIN_ARMAR=1: la imagen del servicio ya se armó aparte (máquinas de desarrollo detrás de un proxy).
[ "${OCKHAM_SIN_ARMAR:-0}" = "1" ] || (cd "$SB" && docker compose build -q ockham)

# Aplica los archivos SQL de una carpeta. Un error detiene la instalación: un SQL a medias no puede pasar
# inadvertido. (Los avisos informativos de PostgreSQL se silencian; los errores no.)
aplicar_sql() {
    CLAVE_SERVICIO="$(grep '^OCKHAM_DB_PASSWORD=' "$SB/.env" | cut -d= -f2-)"
    for sql in "$AQUI"/sql/"$1"/*.sql; do
        docker exec -i -e PGOPTIONS='-c client_min_messages=warning' supabase-db \
            psql -U postgres -v ON_ERROR_STOP=1 -v clave="$CLAVE_SERVICIO" -q < "$sql" \
            || falla "no se pudo aplicar sql/$1/$(basename "$sql"). La instalación queda a medias: corregir y volver a correr."
        echo "  $1/$(basename "$sql")"
    done
}

paso "Arrancando la base de datos y creando lo que el servicio necesita antes de arrancar"
# Primero la base sola: el servicio Ockham entra con un usuario propio, que tiene que existir antes.
(cd "$SB" && docker compose up -d --wait db)
aplicar_sql 1_solo_la_base

paso "Arrancando todo"
(cd "$SB" && docker compose up -d --wait --remove-orphans)

paso "Aplicando las reglas de los archivos"
# Estas reglas van sobre las tablas de Storage, que el propio Storage crea la primera vez que arranca: por eso
# se aplican recién ahora, con todo arriba y sano.
aplicar_sql 2_con_todo_arriba
# Caddy no relee su archivo solo: si cambió, hay que pedírselo.
docker exec ockham-caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || true

paso "Listo"
cat <<EOF

Ockham está arriba en https://$DOMINIO

  Comprobar:        sh $AQUI/verificar.sh $DOMINIO
  Prueba completa:  sh $AQUI/probar.sh $DOMINIO
  Invitar a alguien: sh $AQUI/invitar.sh correo@ejemplo.com
  Conectar Runpod:   sh $AQUI/runpod.sh          (la llave se escribe ahí, sin mostrarse)
  Habilitar recetas: sh $AQUI/habilitar.sh correo@ejemplo.com <receta>
  Ver las claves:    (cd $SB && sh run.sh secrets)     <- no pegarlas en ningún chat ni repositorio
  Panel de datos:    ssh -L 3000:127.0.0.1:3000 USUARIO@$DOMINIO   y abrir http://localhost:3000

Respaldar, fuera de esta máquina: $SB/.env  y  $SB/volumes
EOF
