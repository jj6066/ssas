# AGENTS.md

## Non-negotiable architecture and change-control rules

- Base44 is permanently outside this project's development and deployment
  flow. Use only the local SSAS stack under `/var/www/ssas`: local React/Vite,
  FastAPI, PostgreSQL, Nginx, and the local analysis runtime. Do not use Base44
  CLI, SDK, sandbox, MCP, deployment, previews, or remote resources.
- When a request reveals that the backend system must change, report the
  backend requirement to the user and wait for explicit direction for that
  specific change. Do not independently alter backend API behavior or source,
  authentication/authorization, PostgreSQL schema or migrations, workers,
  services, or production backend configuration just to complete a frontend
  feature.
- State what is missing, the proposed backend change, affected data/services,
  and the verification method. Before the user directs the change, restrict
  work to read-only inspection, diagnosis, and an honest frontend proposal.
- Existing routine-development authorization removes repeated confirmation
  only for work already in scope; it does not authorize inventing or expanding
  backend-system changes.

## Start here

Before changing this project, read `docs/CODEX_HANDOFF.md` completely. It is
the current operational handoff and records deployed paths, completed work,
known issues, verification commands, and the recommended next task.

After every material implementation or deployment change, update
`docs/CODEX_HANDOFF.md` so a new Codex session can resume without relying on
chat history.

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

## Change and deployment rules

- Edit source files, not generated `frontend/dist` assets.
- Build the frontend with `npm run build` from `frontend/`.
- Run `npm run lint`; `npm run typecheck` currently has documented baseline
  JSX typing failures and must not be disabled to hide them.
- Run relevant Python tests and `workers/analysis_healthcheck.py` before
  changing services.
- Preserve `.env/`, `/home/eric/data/trans`, database data, and rollback
  backups.
- Task-specific temporary files and directories created by the agent under
  `/tmp` may be deleted after use without asking the user. Do not pause, ask
  for confirmation, or report that cleanup as a blocker. Resolve the exact
  agent-created paths first and do not delete unrelated `/tmp` contents.
- Validate Nginx before reload and keep service configuration recoverable.
- Never place passwords, API keys, OAuth secrets, or database credentials in
  commands, source files, worklogs, or chat summaries.

## Safety-conflict and TTC scope

- Treat conflict-point geometry and TTC as separate validation stages.
- For TTC work, limit changes to calculation code, verification, migrations,
  and versioned PostgreSQL writes. Do not modify frontend source or
  `frontend/dist` unless the user explicitly requests a frontend change in a
  later message.
- Calculate longitudinal TTC from physical bumper clearance:
  `leader_front_position_m - leader_length_m - ego_front_position_m`, divided
  by positive closing speed. Do not subtract SUMO `minGap`.
- Never overwrite an existing TTC or conflict-analysis result in place. Create
  a new immutable version and preserve formulas, parameters, inputs, and the
  previous version for audit.
- Decision recorded 2026-09-08: the user selected a 1.0 m conflict-point
  tolerance after the read-only sensitivity comparison found 14 accepted
  events at 0.5 m and 15 at both 0.75 m and 1.0 m. Conflict analysis v3 records
  the 1.0 m geometry policy without changing TTC values; v2 remains available
  for audit. Treat 15 as the current geometry-accepted count, keep all events
  subject to QA, and create another immutable version for any later tolerance
  change. Do not modify the frontend for tolerance-only work.

The frontend originated as a Base44 prototype, but Base44 is no longer an
allowed runtime, development, or deployment path. Production authentication,
Site data, uploads, configuration, and all future deployment use only the local
FastAPI/PostgreSQL/Nginx architecture.
