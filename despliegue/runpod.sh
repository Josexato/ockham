#!/bin/sh
#
# Conecta este servidor Ockham con Runpod.
#
# Uso (como root, en el servidor):
#   sh despliegue/runpod.sh llave                      pide la llave de Runpod sin mostrarla y la guarda
#   sh despliegue/runpod.sh endpoint <receta> <id>     dice qué endpoint de Runpod ejecuta una receta
#   sh despliegue/runpod.sh quitar <receta>            deja de ofrecer esa receta
#   sh despliegue/runpod.sh ver                        muestra qué hay configurado (nunca la llave)
#
# La llave se escribe sólo aquí, en la terminal del servidor: no va en un chat, ni en el repositorio, ni llega a los
# teléfonos. Conviene crearla en Runpod restringida a los endpoints que usa Ockham.

set -eu

SB="${OCKHAM_DIR:-/opt/ockham}/supabase"
[ -w "$SB/.env" ] || { echo "No puedo escribir $SB/.env (¿falta instalar, o no eres root?)" >&2; exit 1; }

leer() { grep "^$1=" "$SB/.env" | head -n1 | cut -d= -f2-; }
poner() {
    if grep -q "^$1=" "$SB/.env"; then
        sed -i "s|^$1=.*\$|$1=$2|" "$SB/.env"
    else
        printf '%s=%s\n' "$1" "$2" >> "$SB/.env"
    fi
}
aplicar() {
    (cd "$SB" && docker compose up -d --wait ockham >/dev/null)
    echo "Aplicado: el servicio se reinició con la configuración nueva."
}
sin() { # sin <receta>: la lista de endpoints sin esa receta
    leer OCKHAM_RUNPOD_ENDPOINTS | tr ',' '\n' | grep -v "^$1=" | grep . | paste -sd, - || true
}

case "${1:-}" in
    llave)
        printf 'Llave de Runpod (no se muestra al escribirla): ' >&2
        if [ -t 0 ]; then stty -echo; trap 'stty echo' EXIT; fi
        IFS= read -r LLAVE
        if [ -t 0 ]; then stty echo; trap - EXIT; echo >&2; fi
        case "$LLAVE" in
            ""|*[!A-Za-z0-9_-]*) echo "Eso no parece una llave de Runpod: no se guardó nada." >&2; exit 1 ;;
        esac
        poner OCKHAM_RUNPOD_LLAVE "$LLAVE"
        echo "Llave guardada."
        aplicar
        ;;
    endpoint)
        RECETA="${2:-}"; ID="${3:-}"
        case "$RECETA" in ""|*[!a-z0-9-]*) echo "Uso: sh runpod.sh endpoint <receta> <id del endpoint>" >&2; exit 1 ;; esac
        case "$ID" in ""|*[!A-Za-z0-9]*) echo "El identificador del endpoint sólo lleva letras y números." >&2; exit 1 ;; esac
        RESTO="$(sin "$RECETA")"
        poner OCKHAM_RUNPOD_ENDPOINTS "${RESTO:+$RESTO,}$RECETA=$ID"
        echo "La receta $RECETA la ejecuta el endpoint $ID."
        aplicar
        ;;
    quitar)
        RECETA="${2:-}"
        [ -n "$RECETA" ] || { echo "Uso: sh runpod.sh quitar <receta>" >&2; exit 1; }
        poner OCKHAM_RUNPOD_ENDPOINTS "$(sin "$RECETA")"
        aplicar
        ;;
    ver)
        if [ -n "$(leer OCKHAM_RUNPOD_LLAVE)" ]; then echo "Llave: cargada"; else echo "Llave: falta (sh runpod.sh llave)"; fi
        echo "Endpoints: $(leer OCKHAM_RUNPOD_ENDPOINTS | tr ',' ' ')"
        ;;
    *)
        sed -n '3,9p' "$0" | sed 's/^# \{0,1\}//'
        exit 1
        ;;
esac
