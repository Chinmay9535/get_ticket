#!/bin/sh
set -eu
umask 077
: "${RENDER_EXTERNAL_URL:?Render service URL is required}"
: "${JATRE_RSVP_NAME:?Set the RSVP full name in Render}"
: "${JATRE_RSVP_EMAIL:?Set the RSVP email in Render}"
: "${JATRE_ADMIN_PASSWORD:?Set a dashboard password in Render}"
if [ "${#JATRE_ADMIN_PASSWORD}" -lt 20 ] || [ "${#JATRE_ADMIN_PASSWORD}" -gt 64 ]; then
  printf '%s\n' 'Use a dashboard password of 20 to 64 characters.' >&2
  exit 1
fi
case "${PORT:-10000}" in ''|*[!0-9]*) exit 1 ;; esac
printf '%s\n' "$JATRE_ADMIN_PASSWORD" | htpasswd -ciB /tmp/jatre-auth watch
chmod 644 /tmp/jatre-auth
unset JATRE_ADMIN_PASSWORD
sed "s/RENDER_HTTP_PORT/${PORT:-10000}/g" /app/render/nginx.conf > /tmp/jatre-nginx.conf
export RENDER=true DISPLAY=:99 JATRE_DASHBOARD_PORT=3000
export JATRE_DASHBOARD_ORIGIN="$RENDER_EXTERNAL_URL"
exec supervisord -c /app/render/supervisord.conf
