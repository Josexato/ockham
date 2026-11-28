#!/bin/sh
#
# Prueba de punta a punta: hace por fuera, contra el dominio público, lo mismo que hará un teléfono.
# Crea un usuario de prueba, lo usa y lo borra al terminar.
#
# Uso (como root, en el servidor):
#   sh despliegue/probar.sh ockham.ejemplo.com
#
# Comprueba: invitación, elegir contraseña, entrar, renovar la sesión, que un token de renovación viejo deje de
# servir, subir un archivo por partes y bajarlo idéntico, que nadie pueda tocar la carpeta de otro, y el servicio
# Ockham: perfil, pedir un trabajo, seguirlo hasta que termina y bajar su resultado.

set -eu

DOMINIO="${1:-}"
SB="${OCKHAM_DIR:-/opt/ockham}/supabase"
[ -n "$DOMINIO" ] || { echo "Uso: sh probar.sh ockham.ejemplo.com" >&2; exit 1; }
[ -r "$SB/.env" ] || { echo "No puedo leer $SB/.env" >&2; exit 1; }

# OCKHAM_INSEGURO=1 acepta un certificado no público: sólo para probar en una máquina de desarrollo.
CURL="curl -sS --max-time 60"
if [ "${OCKHAM_INSEGURO:-0}" = "1" ]; then
    CURL="$CURL -k"
    export no_proxy="$DOMINIO" NO_PROXY="$DOMINIO"
fi
URL="https://$DOMINIO"

leer() { grep "^$1=" "$SB/.env" | head -n1 | cut -d= -f2-; }
campo() { sed -n "s/.*\"$1\":\"\([^\"]*\)\".*/\1/p" | head -n1; }
ANON="$(leer ANON_KEY)"
ADMIN="$(leer SERVICE_ROLE_KEY)"

BIEN=0
MAL=0
ok() { BIEN=$((BIEN + 1)); printf '  bien  %s\n' "$1"; }
mal() { MAL=$((MAL + 1)); printf '  MAL   %s\n' "$1"; }
# comprobar "descripción" valor_obtenido valor_esperado
comprobar() { if [ "$2" = "$3" ]; then ok "$1"; else mal "$1 (salió $2, se esperaba $3)"; fi; }

CORREO="prueba-$(date +%s)@example.com"
CLAVE="$(openssl rand -hex 12)"
TMP="$(mktemp -d)"
USUARIO=""

limpiar() {
    if [ -n "$USUARIO" ]; then
        docker exec supabase-db psql -U postgres -q -c "delete from ockham.trabajos where usuario = '$USUARIO'; delete from ockham.perfiles where usuario = '$USUARIO'" >/dev/null 2>&1 || true
        docker exec supabase-db psql -U postgres -q -c "delete from auth.users where id = '$USUARIO'" >/dev/null 2>&1 \
            || echo "  (no se pudo borrar el usuario de prueba $USUARIO: borrarlo desde el panel)"
    fi
    rm -rf "$TMP"
}
trap limpiar EXIT

echo "Probando $URL con el usuario $CORREO"

# ------------------------------------------------------------------ 1. registro cerrado
R="$($CURL -o /dev/null -w '%{http_code}' -X POST "$URL/auth/v1/signup" -H "apikey: $ANON" \
     -H 'Content-Type: application/json' -d "{\"email\":\"$CORREO\",\"password\":\"$CLAVE\"}")"
comprobar "nadie puede registrarse sin invitación" "$R" "422"

# ------------------------------------------------------------------ 2. invitación
CODIGO="$(OCKHAM_DIR="$(dirname "$SB")" sh "$(dirname "$0")/invitar.sh" "$CORREO" | sed -n 's/^ *Código: //p')"
if [ -n "$CODIGO" ]; then ok "se crea una invitación"; else mal "no salió el código de invitación"; exit 1; fi

R="$($CURL -X POST "$URL/auth/v1/verify" -H "apikey: $ANON" -H 'Content-Type: application/json' \
     -d "{\"type\":\"invite\",\"email\":\"$CORREO\",\"token\":\"$CODIGO\"}")"
ACCESO="$(printf '%s' "$R" | campo access_token)"
USUARIO="$(printf '%s' "$R" | sed -n 's/.*"user":{"id":"\([^"]*\)".*/\1/p')"
if [ -n "$ACCESO" ] && [ -n "$USUARIO" ]; then ok "el código de invitación abre una sesión"; else mal "el código no abrió sesión: $R"; exit 1; fi

R="$($CURL -o /dev/null -w '%{http_code}' -X POST "$URL/auth/v1/verify" -H "apikey: $ANON" \
     -H 'Content-Type: application/json' -d "{\"type\":\"invite\",\"email\":\"$CORREO\",\"token\":\"$CODIGO\"}")"
if [ "$R" != "200" ]; then ok "el código no sirve dos veces"; else mal "el código de invitación se pudo usar dos veces"; fi

R="$($CURL -o /dev/null -w '%{http_code}' -X PUT "$URL/auth/v1/user" -H "apikey: $ANON" \
     -H "Authorization: Bearer $ACCESO" -H 'Content-Type: application/json' -d "{\"password\":\"$CLAVE\"}")"
comprobar "el invitado elige su contraseña" "$R" "200"

# ------------------------------------------------------------------ 3. entrar y renovar
R="$($CURL -X POST "$URL/auth/v1/token?grant_type=password" -H "apikey: $ANON" \
     -H 'Content-Type: application/json' -d "{\"email\":\"$CORREO\",\"password\":\"$CLAVE\"}")"
ACCESO="$(printf '%s' "$R" | campo access_token)"
RENOVAR="$(printf '%s' "$R" | campo refresh_token)"
DURA="$(printf '%s' "$R" | sed -n 's/.*"expires_in":\([0-9]*\).*/\1/p')"
if [ -n "$ACCESO" ] && [ -n "$RENOVAR" ]; then ok "entra con correo y contraseña"; else mal "no pudo entrar: $R"; exit 1; fi
comprobar "el credencial de acceso dura 15 minutos" "$DURA" "900"

R="$($CURL -o /dev/null -w '%{http_code}' -X POST "$URL/auth/v1/token?grant_type=password" -H "apikey: $ANON" \
     -H 'Content-Type: application/json' -d "{\"email\":\"$CORREO\",\"password\":\"equivocada-$CLAVE\"}")"
comprobar "una contraseña equivocada no entra" "$R" "400"

R="$($CURL -X POST "$URL/auth/v1/token?grant_type=refresh_token" -H "apikey: $ANON" \
     -H 'Content-Type: application/json' -d "{\"refresh_token\":\"$RENOVAR\"}")"
NUEVO="$(printf '%s' "$R" | campo refresh_token)"
ACCESO2="$(printf '%s' "$R" | campo access_token)"
if [ -n "$NUEVO" ] && [ "$NUEVO" != "$RENOVAR" ]; then ok "renovar entrega un token de renovación nuevo"; else mal "renovar no rotó el token: $R"; fi
[ -n "$ACCESO2" ] && ACCESO="$ACCESO2"

# Auth tolera que se repita el último token usado (un teléfono al que se le cortó la señal antes de guardar el
# nuevo). Lo que no tolera es uno más viejo: por eso se renueva una vez más antes de probar el primero.
R="$($CURL -X POST "$URL/auth/v1/token?grant_type=refresh_token" -H "apikey: $ANON" \
     -H 'Content-Type: application/json' -d "{\"refresh_token\":\"$NUEVO\"}")"
TERCERO="$(printf '%s' "$R" | campo refresh_token)"
if [ -n "$TERCERO" ] && [ "$TERCERO" != "$NUEVO" ]; then ok "renovar otra vez vuelve a rotar"; else mal "la segunda renovación falló: $R"; fi
echo "  ...   esperando 12 s (un token usado tiene 10 s de gracia)"
sleep 12
R="$($CURL -o /dev/null -w '%{http_code}' -X POST "$URL/auth/v1/token?grant_type=refresh_token" -H "apikey: $ANON" \
     -H 'Content-Type: application/json' -d "{\"refresh_token\":\"$RENOVAR\"}")"
if [ "$R" != "200" ]; then ok "un token de renovación de dos vueltas atrás deja de servir"; else mal "un token de renovación de dos vueltas atrás siguió sirviendo"; fi

# Reusar un token viejo se toma como robo y cierra la sesión entera: hay que volver a entrar.
R="$($CURL -X POST "$URL/auth/v1/token?grant_type=password" -H "apikey: $ANON" \
     -H 'Content-Type: application/json' -d "{\"email\":\"$CORREO\",\"password\":\"$CLAVE\"}")"
ACCESO="$(printf '%s' "$R" | campo access_token)"

# ------------------------------------------------------------------ 4. subir por partes y bajar
head -c 8388608 /dev/urandom > "$TMP/captura.bin"   # 8 MB: una parte de 6 MB y otra de 2 MB
HASH="$(sha256sum "$TMP/captura.bin" | cut -d' ' -f1)"
b64() { printf '%s' "$1" | base64 | tr -d '\n'; }
META="bucketName $(b64 capturas),objectName $(b64 "$USUARIO/captura.bin"),contentType $(b64 application/octet-stream)"

$CURL -D "$TMP/cab" -o /dev/null -X POST "$URL/storage/v1/upload/resumable" -H "apikey: $ANON" \
    -H "Authorization: Bearer $ACCESO" -H 'Tus-Resumable: 1.0.0' -H 'Upload-Length: 8388608' \
    -H "Upload-Metadata: $META"
DONDE="$(tr -d '\r' < "$TMP/cab" | sed -n 's/^[Ll]ocation: //p' | head -n1)"
if [ -n "$DONDE" ]; then ok "Storage acepta empezar una subida reanudable"; else mal "no se pudo empezar la subida: $(head -n1 "$TMP/cab")"; fi

if [ -n "$DONDE" ]; then
    case "$DONDE" in http*) ;; *) DONDE="$URL$DONDE" ;; esac
    head -c 6291456 "$TMP/captura.bin" > "$TMP/parte1"
    tail -c 2097152 "$TMP/captura.bin" > "$TMP/parte2"
    R="$($CURL -o /dev/null -w '%{http_code}' -X PATCH "$DONDE" -H "apikey: $ANON" -H "Authorization: Bearer $ACCESO" \
         -H 'Tus-Resumable: 1.0.0' -H 'Upload-Offset: 0' -H 'Content-Type: application/offset+octet-stream' \
         --data-binary "@$TMP/parte1")"
    comprobar "sube la primera parte (6 MB)" "$R" "204"
    # Lo que haría un teléfono al que se le cortó la señal: preguntar hasta dónde llegó.
    $CURL -I -o "$TMP/cab2" "$DONDE" -H "apikey: $ANON" -H "Authorization: Bearer $ACCESO" -H 'Tus-Resumable: 1.0.0' || true
    LLEVA="$(tr -d '\r' < "$TMP/cab2" | sed -n 's/^[Uu]pload-[Oo]ffset: //p' | head -n1)"
    comprobar "el servidor recuerda hasta dónde llegó la subida" "$LLEVA" "6291456"
    R="$($CURL -o /dev/null -w '%{http_code}' -X PATCH "$DONDE" -H "apikey: $ANON" -H "Authorization: Bearer $ACCESO" \
         -H 'Tus-Resumable: 1.0.0' -H 'Upload-Offset: 6291456' -H 'Content-Type: application/offset+octet-stream' \
         --data-binary "@$TMP/parte2")"
    comprobar "sube la segunda parte y cierra el archivo" "$R" "204"

    $CURL -o "$TMP/bajada.bin" "$URL/storage/v1/object/authenticated/capturas/$USUARIO/captura.bin" \
        -H "apikey: $ANON" -H "Authorization: Bearer $ACCESO"
    comprobar "lo que se baja es idéntico a lo que se subió" "$(sha256sum "$TMP/bajada.bin" | cut -d' ' -f1)" "$HASH"
fi

# ------------------------------------------------------------------ 5. cada quien en su carpeta
R="$($CURL -o /dev/null -w '%{http_code}' "$URL/storage/v1/object/authenticated/capturas/$USUARIO/captura.bin" \
     -H "apikey: $ANON" -H "Authorization: Bearer $ANON")"
if [ "$R" != "200" ]; then ok "sin sesión no se puede bajar el archivo"; else mal "el archivo se pudo bajar sin sesión"; fi

AJENA="00000000-0000-0000-0000-000000000000"
META2="bucketName $(b64 capturas),objectName $(b64 "$AJENA/intruso.bin"),contentType $(b64 application/octet-stream)"
R="$($CURL -o /dev/null -w '%{http_code}' -X POST "$URL/storage/v1/upload/resumable" -H "apikey: $ANON" \
     -H "Authorization: Bearer $ACCESO" -H 'Tus-Resumable: 1.0.0' -H 'Upload-Length: 10' -H "Upload-Metadata: $META2")"
if [ "$R" != "201" ]; then ok "no se puede subir a la carpeta de otro usuario"; else mal "se pudo subir a una carpeta ajena"; fi

# ------------------------------------------------------------------ 6. el servicio Ockham
OCK="$URL/ockham/v1"
R="$($CURL "$OCK/salud")"
if printf '%s' "$R" | grep -q '"protocolo":1'; then ok "el servicio Ockham responde y habla el protocolo 1"; else mal "el servicio no responde: $R"; fi
if [ "$(printf '%s' "$R" | campo llave_app)" = "$ANON" ]; then ok "el servicio entrega la llave pública que necesita la app"; else mal "el servicio no entrega la llave de la app"; fi

R="$($CURL -o /dev/null -w '%{http_code}' "$OCK/perfil")"
comprobar "sin credencial no hay perfil" "$R" "401"
R="$($CURL -o /dev/null -w '%{http_code}' "$OCK/perfil" -H "Authorization: Bearer $ANON")"
comprobar "la llave pública de la app no sirve como credencial de usuario" "$R" "401"

R="$($CURL "$OCK/perfil" -H "Authorization: Bearer $ACCESO")"
if printf '%s' "$R" | grep -q "\"usuario\":\"$USUARIO\"" && printf '%s' "$R" | grep -q '"capacidades":\["eco"\]'; then
    ok "el perfil dice quién es el usuario y qué puede hacer"
else
    mal "perfil inesperado: $R"
fi

pedir() { # pedir <id> <cuerpo JSON>  -> imprime el código HTTP y deja la respuesta en $TMP/trabajo
    $CURL -o "$TMP/trabajo" -w '%{http_code}' -X PUT "$OCK/trabajos/$1" -H "Authorization: Bearer $ACCESO" \
        -H 'Content-Type: application/json' -d "$2"
}
TRABAJO="$(cat /proc/sys/kernel/random/uuid)"
CUERPO="{\"receta\":\"eco\",\"parametros\":{\"nota\":\"prueba\"},\"entradas\":[\"$USUARIO/captura.bin\"]}"

comprobar "pedir un trabajo lo deja anotado" "$(pedir "$TRABAJO" "$CUERPO")" "202"
comprobar "repetir el mismo pedido no crea otro trabajo" "$(pedir "$TRABAJO" "$CUERPO")" "200"
comprobar "el mismo identificador con otro pedido se rechaza" \
    "$(pedir "$TRABAJO" "{\"receta\":\"eco\",\"parametros\":{\"nota\":\"otra\"},\"entradas\":[\"$USUARIO/captura.bin\"]}")" "409"

ESTADO=""
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    $CURL -o "$TMP/trabajo" "$OCK/trabajos/$TRABAJO" -H "Authorization: Bearer $ACCESO"
    ESTADO="$(campo estado < "$TMP/trabajo")"
    case "$ESTADO" in succeeded|failed|cancelled|timed_out) break ;; esac
    sleep 1
done
comprobar "el trabajo termina bien" "$ESTADO" "succeeded"
if grep -q "\"sha256\":\"$HASH\"" "$TMP/trabajo"; then ok "el servidor leyó el mismo archivo que se subió"; else mal "la huella del resultado no coincide: $(head -c 300 "$TMP/trabajo")"; fi
if grep -q '"porque":"' "$TMP/trabajo" && grep -q '"supuestos":\[' "$TMP/trabajo" && grep -q '"alternativas":\[' "$TMP/trabajo"; then
    ok "el resultado trae lo elegido, el porqué, los supuestos y las alternativas"
else
    mal "al resultado le faltan partes del veredicto"
fi

R="$($CURL -o "$TMP/informe.json" -w '%{http_code}' \
     "$URL/storage/v1/object/authenticated/capturas/$USUARIO/resultados/$TRABAJO/informe.json" \
     -H "apikey: $ANON" -H "Authorization: Bearer $ACCESO")"
if [ "$R" = "200" ] && grep -q "$HASH" "$TMP/informe.json"; then ok "el usuario baja el archivo de resultado con su propia sesión"; else mal "no se pudo bajar el resultado (código $R)"; fi

nuevo() { cat /proc/sys/kernel/random/uuid; }
comprobar "una receta que no existe se rechaza" \
    "$(pedir "$(nuevo)" "{\"receta\":\"no-existe\",\"entradas\":[\"$USUARIO/captura.bin\"]}")" "403"
comprobar "un parámetro que la receta no declara se rechaza" \
    "$(pedir "$(nuevo)" "{\"receta\":\"eco\",\"parametros\":{\"comando\":\"rm -rf /\"},\"entradas\":[\"$USUARIO/captura.bin\"]}")" "422"
comprobar "no se puede usar como entrada un archivo de otro usuario" \
    "$(pedir "$(nuevo)" "{\"receta\":\"eco\",\"entradas\":[\"$AJENA/captura.bin\"]}")" "422"
comprobar "no se puede salir de la carpeta propia con .." \
    "$(pedir "$(nuevo)" "{\"receta\":\"eco\",\"entradas\":[\"$USUARIO/../$AJENA/captura.bin\"]}")" "422"
comprobar "un archivo que no se subió se rechaza" \
    "$(pedir "$(nuevo)" "{\"receta\":\"eco\",\"entradas\":[\"$USUARIO/no-existe.bin\"]}")" "422"
R="$($CURL -o /dev/null -w '%{http_code}' "$OCK/trabajos/$(nuevo)" -H "Authorization: Bearer $ACCESO")"
comprobar "un trabajo que no existe responde 404" "$R" "404"
N="$(docker exec supabase-db psql -U postgres -tAc "select count(*) from ockham.auditoria where trabajo = '$TRABAJO'" 2>/dev/null || echo 0)"
if [ "$N" -ge 2 ]; then ok "la auditoría registró el pedido y el resultado ($N líneas)"; else mal "la auditoría tiene $N líneas para el trabajo"; fi

# ------------------------------------------------------------------ 7. un trabajo en Runpod (opcional)
# OCKHAM_PROBAR_RUNPOD=1 manda un trabajo de la receta «eco-gpu» al Runpod que el servidor tenga configurado.
# En un servidor real gasta unos segundos de cómputo. OCKHAM_SIMULADOR=http://... es sólo para desarrollo.
if [ "${OCKHAM_PROBAR_RUNPOD:-0}" = "1" ]; then
    OCKHAM_DIR="$(dirname "$SB")" sh "$(dirname "$0")/habilitar.sh" "$CORREO" eco-gpu >/dev/null
    R="$($CURL "$OCK/perfil" -H "Authorization: Bearer $ACCESO")"
    if printf '%s' "$R" | grep -q '"eco-gpu"'; then
        ok "la receta de Runpod aparece al habilitársela al usuario"
    else
        mal "eco-gpu no se ofrece: falta la llave (runpod.sh llave) o su endpoint (runpod.sh endpoint eco-gpu <id>)"
    fi
    esperar() { # esperar <id> <segundos>  -> deja el estado final en $ESTADO
        ESTADO=""
        I=0
        while [ "$I" -lt "$2" ]; do
            $CURL -o "$TMP/trabajo" "$OCK/trabajos/$1" -H "Authorization: Bearer $ACCESO"
            ESTADO="$(campo estado < "$TMP/trabajo")"
            case "$ESTADO" in succeeded|failed|cancelled|timed_out) return 0 ;; esac
            I=$((I + 2)); sleep 2
        done
    }
    GPU="$(nuevo)"
    CUERPO="{\"receta\":\"eco-gpu\",\"parametros\":{\"nota\":\"prueba\"},\"entradas\":[\"$USUARIO/captura.bin\"]}"
    comprobar "pedir un trabajo de Runpod lo deja anotado" "$(pedir "$GPU" "$CUERPO")" "202"
    comprobar "repetirlo no crea otro" "$(pedir "$GPU" "$CUERPO")" "200"
    esperar "$GPU" 300
    comprobar "el trabajo de Runpod termina bien" "$ESTADO" "succeeded"
    if grep -q "\"sha256\":\"$HASH\"" "$TMP/trabajo"; then ok "la máquina de afuera bajó el mismo archivo que se subió"; else mal "la huella no coincide: $(head -c 400 "$TMP/trabajo")"; fi
    R="$($CURL -o "$TMP/informe-gpu.json" -w '%{http_code}' \
         "$URL/storage/v1/object/authenticated/capturas/$USUARIO/resultados/$GPU/informe.json" \
         -H "apikey: $ANON" -H "Authorization: Bearer $ACCESO")"
    if [ "$R" = "200" ] && grep -q "$HASH" "$TMP/informe-gpu.json"; then ok "el usuario baja el archivo que entregó la máquina de afuera"; else mal "no se pudo bajar el resultado de Runpod (código $R)"; fi

    LENTO="$(nuevo)"
    pedir "$LENTO" "{\"receta\":\"eco-gpu\",\"parametros\":{\"espera_s\":60},\"entradas\":[\"$USUARIO/captura.bin\"]}" >/dev/null
    I=0
    while [ "$I" -lt 60 ]; do
        ESTADO="$($CURL "$OCK/trabajos/$LENTO" -H "Authorization: Bearer $ACCESO" | campo estado)"
        case "$ESTADO" in starting|running) break ;; esac
        I=$((I + 1)); sleep 1
    done
    $CURL -o /dev/null -X POST "$OCK/trabajos/$LENTO/cancelar" -H "Authorization: Bearer $ACCESO"
    esperar "$LENTO" 60
    comprobar "un trabajo que corre en Runpod se puede cancelar" "$ESTADO" "cancelled"

    R="$($CURL -o /dev/null -w '%{http_code}' "$OCK/enlaces/no-es-un-secreto/entrada/0")"
    comprobar "un enlace inventado no abre nada" "$R" "404"
    if [ -n "${OCKHAM_SIMULADOR:-}" ]; then
        curl -sS --noproxy '*' "$OCKHAM_SIMULADOR/simulado/estado" > "$TMP/simulado"
        if grep -q "\"$GPU\": 1" "$TMP/simulado"; then ok "el trabajo se envió a la plataforma una sola vez"; else mal "envíos inesperados: $(cat "$TMP/simulado")"; fi
        ENLACE="$(sed -n 's/.*"ultimo_enlace": "\([^"]*\)".*/\1/p' "$TMP/simulado")"
        R="$($CURL -o /dev/null -w '%{http_code}' "$ENLACE")"
        comprobar "el enlace de un trabajo deja de servir cuando el trabajo termina" "$R" "404"
    fi
fi

R="$($CURL -o /dev/null -w '%{http_code}' -X DELETE "$URL/storage/v1/object/capturas/$USUARIO/captura.bin" \
     -H "apikey: $ANON" -H "Authorization: Bearer $ACCESO")"
comprobar "el usuario borra su propio archivo" "$R" "200"

echo
echo "Resultado: $BIEN bien, $MAL mal"
[ "$MAL" = "0" ]
