#!/usr/bin/env bash
# Enable the already-validated renderer without changing secret environment files.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: sudo $0 /absolute/path/to/road-render.json" >&2
  exit 2
fi
if [[ $EUID -ne 0 ]]; then
  echo "Enabling system services requires sudo; model inference does not." >&2
  exit 1
fi
road_config=$(realpath -- "$1")
if [[ ! -f "$road_config" || ! -r "$road_config" ]]; then
  echo "Road-render configuration is not readable." >&2
  exit 1
fi
road_dropin=$(mktemp)
trap 'rm -f -- "$road_dropin"' EXIT
python3 - "$road_config" > "$road_dropin" <<'PY'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
config = json.loads(path.read_text())
model = Path(config['model_path'])
if not model.is_absolute():
    model = path.parent / model
if not (model / 'model.safetensors').is_file():
    raise SystemExit('Configured model checkpoint is missing')
value = str(path).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%')
print('[Service]')
print(f'Environment="SSAS_ROAD_RENDER_CONFIG={value}"')
PY

# Check both destinations before installing either one. Never replace an
# independently edited override with different contents.
for road_unit in ssas-calibration-worker.service ssas-analysis-worker.service; do
  road_target="/etc/systemd/system/${road_unit}.d/road-render.conf"
  if [[ -e "$road_target" ]] && ! cmp -s -- "$road_dropin" "$road_target"; then
    echo "Existing override differs: $road_target" >&2
    exit 1
  fi
done
for road_unit in ssas-calibration-worker.service ssas-analysis-worker.service; do
  install -D -m 0644 -- "$road_dropin" "/etc/systemd/system/${road_unit}.d/road-render.conf"
done
systemctl daemon-reload
systemctl restart ssas-calibration-worker.service ssas-analysis-worker.service
systemctl is-active ssas-calibration-worker.service ssas-analysis-worker.service
echo "Automatic road rendering enabled with $road_config"
