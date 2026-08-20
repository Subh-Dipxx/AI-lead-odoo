#!/bin/bash
set -eu

until pg_isready -h db -p 5432 -U odoo >/dev/null 2>&1; do
  echo "Waiting for Postgres to accept connections..."
  sleep 2
done

mkdir -p /var/log/odoo 2>/dev/null || true
touch /var/log/odoo/odoo.log 2>/dev/null || true

printf "%s\n" "=========================================" "🚀 Odoo AI Lead Gen Starting..." "=========================================" "" "📱 UI URL: http://localhost:8069"
printf "%s\n" "$(date -Iseconds) odoo-startup.sh: launching odoo with /etc/odoo/odoo.conf -d odoo" >> /var/log/odoo/odoo.log || true

# --database=odoo loads the Registry at boot so CronThread has a DB to run
# against. Without this, Odoo 17 only processes cron after the first HTTP
# request that opens the database.
exec /entrypoint.sh --config=/etc/odoo/odoo.conf --database=odoo
