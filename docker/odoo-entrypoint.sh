#!/bin/bash
# Writes /etc/odoo/odoo.conf from environment variables, then runs the
# official image entrypoint. Keeps the master password out of the repo.
set -euo pipefail

: "${ODOO_MASTER_PASSWORD:?ODOO_MASTER_PASSWORD must be set}"

cat > /etc/odoo/odoo.conf <<EOF
[options]
data_dir = /var/lib/odoo
admin_passwd = ${ODOO_MASTER_PASSWORD}
list_db = True
; Listen on all interfaces inside the container; docker-compose publishes
; the port on 127.0.0.1 only, so Odoo is not exposed to the network.
http_interface = 0.0.0.0
EOF

exec /entrypoint.sh "$@"
