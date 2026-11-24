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
