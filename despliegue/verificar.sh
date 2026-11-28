#!/bin/sh
#
# Revisa una instalación de Ockham sin cambiar nada. Sirve después de instalar, después de actualizar, y cada vez
# que algo se vea raro. Para la prueba completa (crea y borra un usuario de prueba) está probar.sh.
#
# Uso (como root, en el servidor):
#   sh despliegue/verificar.sh ockham.ejemplo.com

set -u

DOMINIO="${1:-}"
SB="${OCKHAM_DIR:-/opt/ockham}/supabase"
[ -n "$DOMINIO" ] || { echo "Uso: sh verificar.sh ockham.ejemplo.com" >&2; exit 1; }

CURL="curl -sS --max-time 20"
if [ "${OCKHAM_INSEGURO:-0}" = "1" ]; then
    CURL="$CURL -k"
    export no_proxy="$DOMINIO" NO_PROXY="$DOMINIO"
fi
URL="https://$DOMINIO"

BIEN=0
MAL=0
ok() { BIEN=$((BIEN + 1)); printf '  bien  %s\n' "$1"; }
mal() { MAL=$((MAL + 1)); printf '  MAL   %s\n' "$1"; }
leer() { grep "^$1=" "$SB/.env" 2>/dev/null | head -n1 | cut -d= -f2-; }

# Recién arrancada la máquina, los contenedores tardan alrededor de un minuto en quedar sanos. Se les da hasta dos
# minutos antes de juzgar, para no dar por caído lo que todavía está arrancando.
ESPERA=0
while [ "$ESPERA" -lt 120 ] && docker ps --format '{{.Status}}' 2>/dev/null | grep -q 'health: starting'; do
    [ "$ESPERA" = "0" ] && echo "Hay contenedores arrancando todavía; espero a que terminen (hasta 2 minutos)…"
    sleep 3
    ESPERA=$((ESPERA + 3))
done

echo "Contenedores"
for c in supabase-db supabase-auth supabase-storage supabase-envoy ockham-servicio ockham-caddy; do
    estado="$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' "$c" 2>/dev/null || echo "no existe")"
    case "$estado" in
        "running healthy"|"running ") ok "$c: $estado" ;;
        *) mal "$c: $estado" ;;
    esac
done
for c in supabase-rest realtime-dev.supabase-realtime supabase-edge-functions supabase-imgproxy supabase-pooler supabase-analytics; do
    if docker inspect "$c" >/dev/null 2>&1; then mal "$c está presente y debería estar apagado"; SOBRA=1; fi
done
[ "${SOBRA:-0}" = "0" ] && ok "ninguno de los servicios apagados está corriendo"

echo "Puertos"
# Lo que Docker publica hacia afuera (no en 127.0.0.1): sólo 80 y 443.
PUBLICOS="$(docker ps --format '{{.Ports}}' | tr ',' '\n' | sed -n 's/^ *\(0\.0\.0\.0\|\[::\]\):\([0-9]*\)->.*/\2/p' | sort -un | tr '\n' ' ')"
if [ "$PUBLICOS" = "443 80 " ] || [ "$PUBLICOS" = "80 443 " ]; then ok "Docker publica sólo 80 y 443"; else mal "Docker publica hacia afuera: $PUBLICOS(se esperaba sólo 80 y 443)"; fi
if command -v ss >/dev/null 2>&1; then
    OTROS="$(ss -tlnH 2>/dev/null | awk '{print $4}' | grep -v '^127\.\|^\[::1\]' | sed 's/.*://' | sort -un | grep -v '^\(22\|80\|443\)$' | tr '\n' ' ')"
    if [ -z "$OTROS" ]; then ok "la máquina sólo escucha hacia afuera en 22, 80 y 443"; else mal "la máquina escucha hacia afuera también en: $OTROS"; fi
fi

echo "Lo que se ve desde internet"
cod() { $CURL -o /dev/null -w '%{http_code}' "$@" 2>/dev/null || echo "000"; }
R="$(cod "$URL/salud")"
if [ "$R" = "200" ] && [ "${OCKHAM_INSEGURO:-0}" = "1" ]; then ok "HTTPS responde (certificado sin comprobar: modo de prueba)"; elif [ "$R" = "200" ]; then ok "HTTPS responde y el certificado es válido"; else mal "HTTPS no responde bien (código $R): revisar que el dominio apunte aquí y  docker logs ockham-caddy"; fi
R="$(cod "$URL/storage/v1/status")"; [ "$R" = "200" ] && ok "Storage responde" || mal "Storage no responde (código $R)"
R="$(cod "$URL/auth/v1/settings" -H "apikey: $(leer ANON_KEY)")"; [ "$R" = "200" ] && ok "Auth responde" || mal "Auth no responde (código $R)"
R="$($CURL "$URL/ockham/v1/salud" 2>/dev/null)"
case "$R" in *'"servicio":"ockham"'*) ok "el servicio Ockham responde" ;; *) mal "el servicio Ockham no responde: $R" ;; esac
R="$(cod "$URL/ockham/v1/perfil")"; [ "$R" = "401" ] && ok "el servicio pide credencial" || mal "el perfil sin credencial respondió $R (se esperaba 401)"
for ruta in / /rest/v1/ /realtime/v1/ /functions/v1/ /project/default; do
    R="$(cod "$URL$ruta")"
    [ "$R" = "404" ] && ok "$ruta no está publicado" || mal "$ruta responde $R (se esperaba 404)"
done
R="$(cod -X POST "$URL/auth/v1/signup" -H "apikey: $(leer ANON_KEY)" -H 'Content-Type: application/json' -d '{"email":"nadie@example.com","password":"una-clave-de-prueba-1"}')"
[ "$R" = "422" ] && ok "el registro sin invitación está cerrado" || mal "el registro sin invitación respondió $R (se esperaba 422)"

echo "Datos"
sql() { docker exec supabase-db psql -U postgres -tAc "$1" 2>/dev/null | tr -d ' \r'; }
[ "$(sql "select count(*) from storage.buckets where id = 'capturas' and not public")" = "1" ] \
    && ok "existe el depósito privado «capturas»" || mal "falta el depósito «capturas»: nadie puede subir archivos (volver a correr instalar.sh)"
N="$(sql "select count(*) from pg_policies where schemaname = 'storage' and tablename = 'objects' and policyname like 'ockham:%'")"
[ "$N" = "3" ] && ok "están las 3 reglas que dejan a cada usuario sólo en su carpeta" || mal "hay ${N:-0} de las 3 reglas de acceso a los archivos"
[ "$(sql "select count(*) from information_schema.tables where table_schema = 'ockham' and table_name in ('perfiles', 'trabajos', 'auditoria')")" = "3" ] \
    && ok "existen las tablas del servicio Ockham" || mal "faltan tablas del servicio Ockham"
[ "$(sql "select has_table_privilege('ockham_servicio', 'ockham.auditoria', 'UPDATE') or has_table_privilege('ockham_servicio', 'ockham.auditoria', 'DELETE')")" = "f" ] \
    && ok "el servicio no puede cambiar ni borrar la auditoría" || mal "el servicio tiene permiso para alterar la auditoría"

echo "Claves"
if [ -f "$SB/.env" ]; then
    PERM="$(stat -c '%a' "$SB/.env")"
    [ "$PERM" = "600" ] && ok ".env sólo lo lee root" || mal ".env tiene permisos $PERM (deberían ser 600)"
    for v in POSTGRES_PASSWORD JWT_SECRET ANON_KEY SERVICE_ROLE_KEY DASHBOARD_PASSWORD; do
        if [ "$(leer "$v")" = "$(grep "^$v=" "$SB/.env.example" | head -n1 | cut -d= -f2-)" ]; then
            mal "$v sigue con el valor de ejemplo, que es público"
            EJEMPLO=1
        fi
    done
    [ "${EJEMPLO:-0}" = "0" ] && ok "ninguna clave quedó con el valor de ejemplo"
    [ "$(leer DISABLE_SIGNUP)" = "true" ] && ok "DISABLE_SIGNUP=true" || mal "DISABLE_SIGNUP no está en true"
else
    mal "no existe $SB/.env"
fi

echo "Recursos"
free -m | awk '/^Mem:/ {printf "  memoria: %d MB usados de %d MB\n", $3, $2}'
df -h "$SB" | awk 'NR==2 {printf "  disco:   %s usados de %s (%s)\n", $3, $2, $5}'
echo "  versión de Supabase: $(cat "$SB/.supabase-version" 2>/dev/null || echo 'sin anotar')"

echo
echo "Resultado: $BIEN bien, $MAL mal"
[ "$MAL" = "0" ]
