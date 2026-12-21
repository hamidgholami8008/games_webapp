#!/bin/bash
# One-time bootstrap for the existing Ubuntu Nginx + Certbot installation.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ $EUID == 0 ]] || { echo 'Run this script with sudo.'; exit 1; }
domain=gamedeck.duckdns.org
site="/etc/nginx/sites-available/$domain"
enabled="/etc/nginx/sites-enabled/$domain"
webroot=/var/www/gamedeck-acme
if [[ -e "$site" || -L "$site" || -e "$enabled" || -L "$enabled" ]]; then
    echo "An existing configuration for $domain must be reviewed first."
    exit 1
fi
nginx -t
systemctl is-active --quiet nginx
systemctl is-enabled --quiet certbot.timer
systemctl is-active --quiet certbot.timer
# This host already runs nginx -t and reloads Nginx for every renewal.
test -x /etc/letsencrypt/renewal-hooks/deploy/rabet-nginx
install -d -o root -g root -m 755 "$webroot"
rollback() {
    echo 'Rolling back only the new GameDeck site.'
    if [[ $(readlink "$enabled") == "$site" ]]; then unlink "$enabled"; fi
    if [[ -f "$site" ]]; then unlink "$site"; fi
    nginx -t && systemctl reload nginx
}
trap rollback ERR
cat > "$site" <<'HTTP'
server {
    listen 80;
    server_name gamedeck.duckdns.org;
    location ^~ /.well-known/acme-challenge/ { root /var/www/gamedeck-acme; }
    location / { return 301 https://gamedeck.duckdns.org$request_uri; }
}
HTTP
ln -s "$site" "$enabled"
nginx -t
systemctl reload nginx
certbot certonly --webroot -w "$webroot" --non-interactive --agree-tos \
    --keep-until-expiring --cert-name "$domain" -d "$domain"
cat >> "$site" <<'HTTPS'

server {
    listen 443 ssl;
    server_name gamedeck.duckdns.org;
    ssl_certificate /etc/letsencrypt/live/gamedeck.duckdns.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/gamedeck.duckdns.org/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
    client_max_body_size 32k;
    add_header Strict-Transport-Security "max-age=15552000" always;
    add_header X-Robots-Tag "noindex, nofollow" always;
    access_log off;
    location / {
        proxy_set_header Host gamedeck.duckdns.org;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_pass http://127.0.0.1:4182;
    }
}
HTTPS
nginx -t
systemctl reload nginx
trap - ERR
echo "HTTPS ready for $domain. The upstream may still be starting."
certbot renew --cert-name "$domain" --dry-run --non-interactive
echo 'GameDeck certificate renewal check passed.'
