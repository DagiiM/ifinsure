#!/usr/bin/env bash
set -euo pipefail
# This script creates and destroys a disposable local stack, not a production server.
[[ "${GITHUB_ACTIONS:-}" == true ]] || { echo 'Use an isolated CI runner'; exit 1; }
[[ -z "$(docker ps -aq --filter name=ifinsure_)" ]] || { echo 'Existing iFinsure containers detected'; exit 1; }
docker network create ifinsure_network
dc() { docker compose --env-file .env.production -f provisioning/docker-compose.yml -f "provisioning/load/compose.${PERF_SIZE:-4}.yml" "$@"; }
cleanup() {
  dc logs --tail=30 app nginx > perf-results/container-tail.txt 2>&1 || true
  dc down -v --remove-orphans
  docker network rm ifinsure_network || true
  rm -f media/perf-sessions.json
}
trap cleanup EXIT
cp provisioning/.env.production.template .env.production
sed -i "s/^DJANGO_SECRET_KEY=.*/DJANGO_SECRET_KEY=$(openssl rand -hex 32)/;s/^DB_PASSWORD=.*/DB_PASSWORD=$(openssl rand -hex 24)/" .env.production
sed -i "s|^INTEGRATION_ENCRYPTION_KEYS=.*|INTEGRATION_ENCRYPTION_KEYS=$(openssl rand -base64 32 | tr '+/' '-_')|" .env.production
workers=4
[[ "${PERF_SIZE:-4}" == 2 ]] && workers=2
printf '\nIFINSURE_DISPOSABLE_CI=1\nWEB_WORKERS=%s\nWEB_THREADS=4\n' "$workers" >> .env.production
chmod 600 .env.production
mkdir -p media staticfiles logs certbot/conf certbot/www perf-results
sudo chown -R 1000:1000 media staticfiles logs
dc up -d --wait db redis
dc run --rm -T app python manage.py migrate --noinput
dc run --rm -T app python manage.py collectstatic --noinput
dc run --rm -T app python manage.py shell < provisioning/performance_seed.py
dc up -d --wait app nginx
curl -fsS http://127.0.0.1/health/
docker pull grafana/k6:1.0.0
profiles="dynamic:25 dynamic:50 dynamic:100 mixed:250 mixed:1000 dynamic:1000 api:1000"
case "${PERF_PROFILE:-all}" in
  all) [[ "${PERF_DURATION:-30s}" != 60m ]] || { echo "Choose a single soak profile for 60m"; exit 1; } ;;
  dynamic:25|dynamic:50|dynamic:100|mixed:250|mixed:1000|dynamic:1000|api:1000) profiles="$PERF_PROFILE" ;;
  *) echo "Invalid profile"; exit 1 ;;
esac
for profile in $profiles; do
  workload=${profile%:*}; rate=${profile#*:}
  mkdir -p "perf-results/$workload-$rate"
  docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' > "perf-results/$workload-$rate/resources-before.txt"
  # Capture resource observations while the load is active, not just after it.
  (
    while true; do
      date -u +%FT%TZ
      docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}'
      sleep 2
    done
  ) > "perf-results/$workload-$rate/resources-during.txt" &
  sampler=$!
  # Keep every result even when a threshold fails; the workflow checks results after all profiles.
  set +e
  docker run --rm --network host --user "$(id -u):$(id -g)" \
    -v "$PWD/provisioning/load:/scripts:ro" -v "$PWD/media:/fixtures:ro" \
    -v "$PWD/perf-results/$workload-$rate:/results" \
    -e WORKLOAD="$workload" -e RATE="$rate" -e DURATION="${PERF_DURATION:-30s}" \
    grafana/k6:1.0.0 run /scripts/mixed.js
  rc=$?
  kill "$sampler" 2>/dev/null || true
  wait "$sampler" 2>/dev/null || true
  set -e
  printf '%s\n' "$rc" > "perf-results/$workload-$rate/exit-code"
  docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' > "perf-results/$workload-$rate/resources-after.txt"
done
python - <<'PY'
from pathlib import Path
import json
failed = False
for p in sorted(Path('perf-results').glob('*/exit-code')):
    summary = p.with_name('summary.json')
    if summary.exists():
        print("PERF_RESULT", summary.read_text())
    failed |= p.read_text().strip() != '0' or not summary.exists()
raise SystemExit(int(failed))
PY
