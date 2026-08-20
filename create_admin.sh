#!/bin/sh
set -e

# Usage: ./create_admin.sh [login] [email] [password]
# Example: ./create_admin.sh admin admin@example.com MySecur3P@ss
# If docker requires sudo on your system, run with sudo.

LOGIN=${1:-admin}
EMAIL=${2:-${LOGIN}@example.com}
PASSWORD=${3:-admin}

PYFILE=$(mktemp /tmp/odoo_admin.XXXX.py)
cat > "$PYFILE" <<PY
u = env['res.users'].search([('login','=', '${LOGIN}')], limit=1)
if u:
    u.sudo().write({'password': '${PASSWORD}', 'email': '${EMAIL}'})
    print('Updated user: ${LOGIN}')
else:
    u = env['res.users'].create({'name': 'Administrator', 'login': '${LOGIN}', 'email': '${EMAIL}', 'password': '${PASSWORD}'})
    print('Created user: %s' % u.login)
PY

# Run the one-off Odoo shell using compose (disable TTY to allow heredoc/stdin)
docker compose run --rm -T odoo odoo shell -d odoo < "$PYFILE"
rc=$?
rm -f "$PYFILE"
exit $rc
