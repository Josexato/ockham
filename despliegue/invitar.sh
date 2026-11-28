#!/bin/sh
#
# Invita a una persona a este servidor Ockham. El registro está cerrado: ésta es la única forma de crear un usuario.
#
# Uso (como root, en el servidor):
#   sh despliegue/invitar.sh correo@ejemplo.com
#
# Imprime un código de un solo uso. Hay que hacérselo llegar a la persona por un canal de confianza: con su correo y
# ese código, la app le deja elegir su contraseña. No se manda ningún correo: el servidor no necesita casilla.

set -eu

CORREO="${1:-}"
SB="${OCKHAM_DIR:-/opt/ockham}/supabase"
[ -n "$CORREO" ] || { echo "Uso: sh invitar.sh correo@ejemplo.com" >&2; exit 1; }
[ -r "$SB/.env" ] || { echo "No puedo leer $SB/.env (¿falta instalar, o no eres root?)" >&2; exit 1; }

leer() { grep "^$1=" "$SB/.env" | head -n1 | cut -d= -f2-; }
LLAVE="$(leer SERVICE_ROLE_KEY)"

# Se llama a Auth por dentro de la red de Docker: la llave de administración no sale de la máquina.
RESPUESTA="$(docker exec -e LLAVE="$LLAVE" -e CORREO="$CORREO" supabase-auth sh -c '
    wget -q -O - --header "Authorization: Bearer $LLAVE" --header "apikey: $LLAVE" \
         --header "Content-Type: application/json" \
         --post-data "{\"type\":\"invite\",\"email\":\"$CORREO\"}" \
         http://localhost:9999/admin/generate_link' 2>&1)" || {
    echo "Auth rechazó la invitación:" >&2
    echo "$RESPUESTA" >&2
    exit 1
}

CODIGO="$(printf '%s' "$RESPUESTA" | sed -n 's/.*"email_otp":"\([^"]*\)".*/\1/p')"
[ -n "$CODIGO" ] || { echo "Auth respondió algo inesperado:" >&2; echo "$RESPUESTA" >&2; exit 1; }

cat <<FIN
Invitación creada para $CORREO

  Código: $CODIGO

Vale una sola vez. En la app: encender Ockham, «Tengo una invitación», y escribir el correo y este código.
FIN
