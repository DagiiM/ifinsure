#!/usr/bin/env bash
# Run the ifinsure notify tests against a REAL ifinsta/notify stack in sandbox mode.
#
#   NOTIFY_DIR          checkout of ifinsta/notify at the commit pinned by ifinsta/notify-plugin
#                       (default: ../notify)
#   NOTIFY_TARGET_DIR   cargo target dir (default: $NOTIFY_DIR/target)
#   NOTIFY_PORT_BASE    first of five free ports (default: 17700)
#   PYTHON              interpreter with ifinsure's requirements (default: python3)
#
# Adapted from ifinsta/notify-plugin tests/run_notify_e2e.sh: builds the binaries if missing,
# starts the four sandbox channel plugins and the server on loopback with throwaway secrets
# and state, runs apps.notifications.test_notify_e2e, and stops everything.
# Nothing leaves the machine; every provider is a simulator.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
notify="${NOTIFY_DIR:-$here/../notify}"
notify="$(cd "$notify" && pwd)"
target="${NOTIFY_TARGET_DIR:-$notify/target}"
base="${NOTIFY_PORT_BASE:-17700}"
py="${PYTHON:-python3}"
work="$(mktemp -d)"
pids=()

cleanup() {
  for pid in "${pids[@]:-}"; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT

echo "notify checkout: $(git -C "$notify" rev-parse HEAD)"

if [ ! -x "$target/debug/notify-server" ]; then
  (cd "$notify" && cargo build --locked \
    -p notify-server -p ifinmail-plugin -p sms-plugin -p whatsapp-plugin -p in-app-plugin \
    --target-dir "$target")
fi

api_key="nt_test_$("$py" -c 'import secrets;print(secrets.token_hex(24))')"
plugin_token="$("$py" -c 'import secrets;print(secrets.token_hex(32))')"

"$py" - "$notify/config/notify.dev.toml" "$work/notify.toml" "$base" "$work" <<'PY'
import sys
src, dst, base, work = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
text = open(src, encoding="utf-8").read()
for port in (7700, 7711, 7712, 7713, 7714):
    text = text.replace(f"127.0.0.1:{port}", f"127.0.0.1:{base + port - 7700}")
text = text.replace("var/notify.sqlite", f"{work}/notify.sqlite")
open(dst, "w", encoding="utf-8").write(text)
PY

export NOTIFY_API_KEY="$api_key" NOTIFY_PLUGIN_TOKEN="$plugin_token" RUST_LOG=warn
ports=(ifinmail-plugin:$((base + 11)) sms-plugin:$((base + 12)) whatsapp-plugin:$((base + 13)) in-app-plugin:$((base + 14)))
for entry in "${ports[@]}"; do
  name="${entry%%:*}"; port="${entry##*:}"
  NOTIFY_PLUGIN_BIND="127.0.0.1:$port" NOTIFY_PLUGIN_DB="$work/$name.sqlite" \
    bash -c 'cd "$1" && exec "$2"' _ "$notify" "$target/debug/$name" >"$work/$name.log" 2>&1 &
  pids+=("$!")
done
for entry in "${ports[@]}"; do
  port="${entry##*:}"
  for _ in $(seq 1 100); do
    curl -fsS --noproxy '*' "http://127.0.0.1:$port/health" >/dev/null 2>&1 && break
    sleep 0.1
  done
done
(cd "$notify" && exec "$target/debug/notify-server" all "$work/notify.toml" >"$work/notify-server.log" 2>&1) &
pids+=("$!")
for _ in $(seq 1 100); do
  curl -fsS --noproxy '*' "http://127.0.0.1:$base/health" >/dev/null 2>&1 && break
  sleep 0.1
done
curl -fsS --noproxy '*' "http://127.0.0.1:$base/health" >/dev/null || {
  echo "notify-server did not start"; head -15 "$work/notify-server.log"; exit 1; }

cd "$here"
NOTIFY_E2E_ENDPOINT="http://127.0.0.1:$base" NOTIFY_E2E_KEY="$api_key" \
  DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-config.settings.ci}" \
  "$py" manage.py test apps.notifications.test_notify_e2e --noinput -v 2 "$@"
