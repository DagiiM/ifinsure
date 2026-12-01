#!/usr/bin/env bash
# Run only in disposable GitHub Actions runners. Never point at an existing host.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == "true" ]] || { echo "CI-only smoke script"; exit 1; }
[[ -z "$(docker ps -aq --filter name=ifinsure_)" ]] || { echo "Existing containers detected"; exit 1; }
docker network create ifinsure_network
dc() { docker compose --env-file .env.production -f provisioning/docker-compose.yml "$@"; }
cleanup() { dc down -v --remove-orphans; docker network rm ifinsure_network 2>/dev/null || true; }
trap cleanup EXIT
cp provisioning/.env.production.template .env.production
# Dedicated synthetic secrets, never taken from a real environment.
sed -i "s/^DJANGO_SECRET_KEY=.*/DJANGO_SECRET_KEY=$(openssl rand -hex 32)/" .env.production
sed -i "s/^DB_PASSWORD=.*/DB_PASSWORD=$(openssl rand -hex 24)/" .env.production
sed -i "s|^INTEGRATION_ENCRYPTION_KEYS=.*|INTEGRATION_ENCRYPTION_KEYS=$(openssl rand -base64 32 | tr '+/' '-_')|" .env.production
printf '\nIFINSURE_DISPOSABLE_CI=1\nSTORAGE_ACCEL_REDIRECT=True\n' >> .env.production
chmod 600 .env.production
mkdir -p media staticfiles logs certbot/conf certbot/www
sudo chown -R 1000:1000 media staticfiles logs
dc up -d --wait db redis
dc run --rm -T app python manage.py release_preflight --allow-http-test --before-migrate
dc run --rm -T app python manage.py migrate --noinput
dc run --rm -T app python manage.py release_preflight --allow-http-test
dc run --rm -T app python manage.py collectstatic --noinput
dc run --rm -T app python manage.py shell < provisioning/ci_seed.py
dc up -d --wait app nginx broker notification-worker
dc exec -T nginx nginx -t
curl --fail --silent --show-error http://127.0.0.1/health/
python provisioning/ci_browser_smoke.py
