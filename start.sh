#!/bin/sh
set -e

# Start services in detached mode (passes through any extra args)
# Prefer `docker compose` (Docker CLI plugin), fall back to `docker-compose` binary.
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 2>/dev/null; then
  COMPOSE_CMD="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE_CMD="docker-compose"
else
  echo "Error: neither 'docker compose' nor 'docker-compose' is available."
  echo "Install Docker Compose or enable the Docker Compose plugin for Docker CLI."
  echo "Examples:"
  echo "  sudo apt-get install docker-compose-plugin    # Debian/Ubuntu (adds 'docker compose')"
  echo "  sudo curl -L \"https://github.com/docker/compose/releases/download/1.29.2/docker-compose-$(uname -s)-$(uname -m)\" -o /usr/local/bin/docker-compose && sudo chmod +x /usr/local/bin/docker-compose  # install binary"
  exit 1
fi

# Start services: default to 'up -d' when no args provided; otherwise pass user args
if [ "$#" -eq 0 ]; then
  $COMPOSE_CMD up -d
else
  $COMPOSE_CMD "$@"
fi

# Give a short pause for services to initialize
sleep 1

# Determine published host port for container port 8069
HOST_PORT="8069"
# Prefer docker inspect on known container name
if command -v docker >/dev/null 2>&1; then
  if docker inspect ai_lead_gen_odoo >/dev/null 2>&1; then
    HOST_PORT=$(docker inspect --format '{{ (index (index .NetworkSettings.Ports "8069/tcp") 0).HostPort }}' ai_lead_gen_odoo 2>/dev/null || echo "$HOST_PORT")
  else
    # Try to find a container that publishes 8069 and extract host port
    PORTMAP=$(docker ps --format '{{.Names}} {{.Ports}}' | grep -m1 '8069' || true)
    if [ -n "$PORTMAP" ]; then
      HOST_PORT=$(echo "$PORTMAP" | sed -n "s/.*:\([0-9]*\)->8069.*/\1/p" || echo "$HOST_PORT")
    fi
  fi
fi

cat <<END_MESSAGE
=========================================
🚀 Odoo AI Lead Gen started
=========================================

📱 UI URL: http://localhost:${HOST_PORT}

To view logs: $COMPOSE_CMD logs -f odoo
To stop: $COMPOSE_CMD down

END_MESSAGE
