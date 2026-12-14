#!/usr/bin/env bash
# User-authorized local release: account management + earth runtime isolation.
set -euo pipefail
if [[ $(id -u) -ne 0 ]]; then
  echo 'Run with sudo: sudo bash /var/www/ssas/deploy/deploy-account-management.sh' >&2
  exit 1
fi
if [[ $(hostname) != wenzao1 ]]; then
  echo 'This release is only authorized for wenzao1.' >&2
  exit 1
fi
cd /var/www/ssas
run_as_eric() { runuser -u eric -- env PYTHONNOUSERSITE=1 "$@"; }
run_as_eric /home/eric/anaconda3/envs/earth/bin/python workers/check_service_python_isolation.py
run_as_eric /home/eric/anaconda3/envs/earth/bin/python - <<'PY'
import sys
sys.path.insert(0,'tests')
from api_test_runtime import load_backend
b=load_backend();b.pool.open()
from ssas_api.job_scheduler import job_counts
try:
 with b.pool.connection() as conn,conn.cursor() as cur:
  counts=job_counts(cur)
  if counts['running_jobs'] or counts['queued_jobs']:
   raise SystemExit('Worker has active or queued jobs; release aborted without changing services.')
  print('Worker idle; safe to restart.')
finally:b.pool.close()
PY
candidate=$(mktemp -d /tmp/ssas-accounts-release.XXXXXXXX)
chown eric:eric "$candidate"
run_as_eric /usr/bin/npm --prefix frontend run build -- --outDir "$candidate"
release_backup="/var/www/ssas/deploy/backups/account-management-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$release_backup"
cp -a frontend/dist "$release_backup/frontend-dist"
unit_dir=/etc/systemd/system/ssas-analysis-worker.service.d
if [[ -f "$unit_dir/30-ssas-python-isolation.conf" ]]; then
  cp -a "$unit_dir/30-ssas-python-isolation.conf" "$release_backup/30-ssas-python-isolation.conf"
fi
install -D -m 0644 deploy/systemd/30-ssas-python-isolation.conf "$unit_dir/30-ssas-python-isolation.conf"
systemctl daemon-reload
systemctl restart ssas-analysis-worker.service
systemctl restart ssas-api.service
run_as_eric /home/eric/anaconda3/envs/earth/bin/python workers/check_service_python_isolation.py --require-active
# Give the freshly started API bounded startup time; each failed probe is visible.
ready=0
for attempt in 1 2 3 4 5 6 7 8 9 10; do
  if curl --fail --silent --show-error http://127.0.0.1:8000/openapi.json -o "$candidate/openapi.json"; then ready=1; break; fi
  sleep 1
done
[[ "$ready" = 1 ]] || { echo 'API startup failed; frontend remains unchanged.' >&2; exit 1; }
/usr/bin/python3 - "$candidate/openapi.json" <<'PY'
import json,sys
paths=json.load(open(sys.argv[1]))['paths']
assert 'get' in paths['/api/admin/users']
assert 'post' in paths['/api/admin/users/{user_id}/disable']
print('Both live account-management API routes are available.')
PY
# Keep previous hashed assets for tabs open before deployment; publish HTML last.
cp -a "$candidate/assets/." frontend/dist/assets/
find "$candidate" -mindepth 1 -maxdepth 1 ! -name assets ! -name index.html ! -name openapi.json -exec cp -a '{}' frontend/dist/ \;
install -o eric -g eric -m 0644 "$candidate/index.html" frontend/dist/.index.html.next
mv frontend/dist/.index.html.next frontend/dist/index.html
systemctl is-active ssas-api.service ssas-analysis-worker.service
curl --fail --silent --show-error http://127.0.0.1/api/health
curl --fail --silent --show-error http://127.0.0.1/ -o "$candidate/served.html"
cmp "$candidate/served.html" frontend/dist/index.html
printf '\nDeployment completed. Previous frontend saved at %s\n' "$release_backup"
