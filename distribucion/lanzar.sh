#!/bin/sh
# Relocatable launcher for the frozen application. Do not rely on a Conda CA path.
set -eu
raiz=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ -z "${SSL_CERT_FILE:-}" ]; then
    if [ -r /etc/ssl/certs/ca-certificates.crt ]; then
        SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
    else
        SSL_CERT_FILE="$raiz/_internal/ssl/cacert.pem"
    fi
    export SSL_CERT_FILE
fi
if [ -z "${REQUESTS_CA_BUNDLE:-}" ]; then
    REQUESTS_CA_BUNDLE="$SSL_CERT_FILE"
    export REQUESTS_CA_BUNDLE
fi
# Qt's fallback glyph lookup must not mix caches written by a different
# Fontconfig version. The bundle has its own known fonts and cache namespace.
if [ -r "$raiz/_internal/fonts.conf" ]; then
    FONTCONFIG_FILE="${ORBIT_CALC_FONTCONFIG_FILE:-$raiz/_internal/fonts.conf}"
    export FONTCONFIG_FILE
    unset FONTCONFIG_PATH
fi
exec "$raiz/orbit_calc" "$@"
