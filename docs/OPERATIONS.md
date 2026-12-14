# Local operations reference

Read before runtime, deployment, service, or environment work.
Recorded configuration carried forward on 2026-11-24; inspect live state before acting.
This reference grants no deployment or service-change authorization.

## Production layout

`/var/www/ssas` is the sole canonical source tree. Do not edit or deploy from
`/home/eric/Projects/aerialdata8`; it is only a pre-consolidation rollback
snapshot. `aerialdata/` below is an SSAS backend component, not a separate
application or project.

- `frontend/`: React/Vite source. Nginx serves only `frontend/dist/`.
- `backend/ssas_api/`: FastAPI source.
- `aerialdata/`: video, geocoding, tracking, kinematics, safety, and SUMO code.
- `workers/`: background-worker utilities and runtime health checks.
- `tests/`: backend and analysis regression tests.
- `migrations/`: PostgreSQL migrations.
- `deploy/`: installed config sources, activation script, and rollback backups.
- `.env/`: secrets. Never print, copy into documentation, expose through
  Nginx, or commit these files.

Large case data is outside the application tree at
`/home/eric/data/trans/<casename>/`. The database `_systeminfo` table is the
source of truth for `root_path` and `trans_directory`.

## Runtime and services

- Conda analysis Python: `/home/eric/anaconda3/envs/earth/bin/python`.
- The API temporarily still starts with `/opt/ssas-api/.venv/bin/uvicorn`.
  Environment consolidation into `earth` is planned but not yet deployed.
- `ssas-api.service` listens on `127.0.0.1:8000`.
- Nginx listens on port 80 and proxies `/api/` to FastAPI.
- PostgreSQL database: `ssas`.
- SUMO is installed under `/usr/share/sumo`; do not install a separate PyPI
  `traci` unless the OS SUMO integration is intentionally replaced.

Do not run long video analysis inside an HTTP request. Use the existing durable
`core.analysis_job` queue and `ssas-analysis-worker.service` entry point.

The worker runtime configuration is `/etc/ssas/ssas-worker.env`. Never point a
service back at a development checkout or store its secrets in this tree.

## Verification and recovery

- Before service changes, run relevant Python tests and `workers/analysis_healthcheck.py`.
- Validate Nginx before reload; keep service configuration recoverable.
- Preserve secrets, case data, database data, and rollback backups.
- Service/current-data ownership was recorded as `eric:eric`; do not change permissions
  or weaken protection of secrets and `/etc` configuration to complete a task.
- Backend-only work does not run frontend builds or modify `frontend/dist`.
  Only after explicit authorization for a specific frontend change: build with
  `npm run build` in `frontend/`, run `npm run lint`, and report typecheck results.
  Existing JSX typecheck failures must not be disabled to hide them.

## Torch/TorchVision isolation (2026-12-07)

On wenzao1, the direct systemd Python invocation does not activate Conda's
configured `PYTHONNOUSERSITE=1`. Without it, `~/.local` Torch 2.14.0+cu130
overrides earth's Torch 2.13.0+cu130 and breaks TorchVision 0.28.0+cu130
(`torchvision::nms` / undefined CUDA symbol). Do not reinstall packages to
resolve this diagnosed path conflict.

The prepared worker drop-in is `deploy/systemd/30-ssas-python-isolation.conf`.
`workers/check_service_python_isolation.py` checks the running worker's real
environment with isolation applied, including full analysis health and CPU/CUDA
NMS; `--require-active` additionally requires isolation in the live process.
It reads environment values privately and does not print secrets.

Deployment completed on wenzao1 at 2026-12-07 23:27 Asia/Taipei using:
`sudo bash /var/www/ssas/deploy/deploy-account-management.sh`. The script checks
health and idle queues, builds a candidate, backs up the frontend, installs the
worker drop-in, restarts worker/API, verifies health and routes, then publishes
the frontend with HTML last. Backups are under `deploy/backups/account-management-*`.
The script does not modify accounts or analysis data. Live services, API routes, published index and worker isolation/CPU/CUDA NMS
were verified successfully. Backup: `deploy/backups/account-management-20261207-232725`.
