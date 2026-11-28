#!/bin/sh
#
# Le habilita a una persona una receta que no está abierta a todos (las que gastan GPU), o le cambia el presupuesto.
#
# Uso (como root, en el servidor):
#   sh despliegue/habilitar.sh correo@ejemplo.com <receta>             habilita la receta
#   sh despliegue/habilitar.sh correo@ejemplo.com --quitar <receta>    la deshabilita
#   sh despliegue/habilitar.sh correo@ejemplo.com --gpu <segundos>     segundos de GPU que puede gastar por día
#
# La persona tiene que haber entrado al menos una vez con su invitación.

set -eu

CORREO="${1:-}"
QUE="${2:-}"
[ -n "$CORREO" ] && [ -n "$QUE" ] || { sed -n '3,10p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 1; }

sql() { docker exec -i supabase-db psql -U postgres -v ON_ERROR_STOP=1 -tA -v correo="$CORREO" -v valor="$1"; }

case "$QUE" in
    --gpu)
        case "${3:-}" in ""|*[!0-9]*) echo "Faltan los segundos (un número)." >&2; exit 1 ;; esac
        CAMBIO="segundos_gpu_dia = :'valor'::integer"; VALOR="$3" ;;
    --quitar)
        [ -n "${3:-}" ] || { echo "Falta la receta." >&2; exit 1; }
        CAMBIO="recetas = array_remove(recetas, :'valor')"; VALOR="$3" ;;
    *)
        case "$QUE" in *[!a-z0-9-]*) echo "Nombre de receta no válido: $QUE" >&2; exit 1 ;; esac
        CAMBIO="recetas = array(select distinct unnest(recetas || array[:'valor']))"; VALOR="$QUE" ;;
esac

SALIDA="$(sql "$VALOR" <<FIN
insert into ockham.perfiles (usuario) select id from auth.users where email = :'correo' on conflict do nothing;
update ockham.perfiles set $CAMBIO
 where usuario = (select id from auth.users where email = :'correo')
 returning 'recetas: ' || array_to_string(recetas, ', ') || ' | GPU por día: ' || segundos_gpu_dia || ' s';
FIN
)"
[ -n "$SALIDA" ] || { echo "No hay ningún usuario con el correo $CORREO." >&2; exit 1; }
echo "$CORREO -> $SALIDA"
