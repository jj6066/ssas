# AGENTS.md

## Non-negotiable architecture and change-control rules

- Decision recorded 2026-09-12: future Codex work is backend-only. Do not edit
  frontend source under `frontend/src` or `frontend/public`, and do not rebuild,
  replace, or otherwise modify `frontend/dist`. Backend work may inspect the
  frontend read-only when necessary to diagnose an API contract, but must not
  implement a frontend fix. If a request cannot be completed without a
  frontend change, stop and obtain a new explicit user direction that lifts
  this restriction for that specific change.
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
- Decision recorded 2026-10-02: obtain the user's explicit approval before
  introducing hardcoded values. Site/case names, Run/Project/Site IDs, paths,
  geometry, video regions and selected frames must come from authoritative
  data or explicit configuration/arguments. Do not move case-specific literals
  into a shared default or silently substitute another case when data is
  missing. Existing user-approved calculation rules remain in force.
- Decision recorded 2026-10-02: each API tested in future work must have an
  explicitly runnable frontend-style HTTP test program under `tests/`.
  Reuse `tests/api_client.py`; supply deployment URLs, credentials and target
  IDs through arguments/runtime environment instead of case-specific defaults.
  Keep live mutation programs separate from automatic pytest collection; do not
  use rollback/restore or automatic retries to hide failed API tests.
- Follow-up decision recorded 2026-10-02: local API test programs accept
  `username` without login/password/Cookie. Use `tests/api_test_runtime.py` to
  resolve an existing account and override identity only in the in-process
  FastAPI test app. Keep actual route membership/role checks; do not add a
  username authentication bypass to the deployed API or alter its services.
- Follow-up decision recorded 2026-10-02: the test CLI uses `--user` and
  `--sitename` and must run as the normal development user without sudo or a
  manual service-environment sourcing step. Reuse the running local API's
  accessible database configuration when no explicit test environment is set;
  do not add extra approval, backup/restore or permission-changing workflows.

## Start here

Before changing this project, read `docs/CODEX_HANDOFF.md` completely. It is
the current operational handoff and records deployed paths, completed work,
known issues, verification commands, and the recommended next task.

After every material implementation or deployment change, update
`docs/CODEX_HANDOFF.md` so a new Codex session can resume without relying on
chat history.

Decision recorded 2026-11-16: keep `docs/CODEX_HANDOFF.md` as the single compact
current handoff, not an indefinitely growing daily log. Read this current file
completely; do not routinely read historical archives. The previous 13,495-line
notebook is preserved in `docs/archive/CODEX_HANDOFF.before-2026-11-16.md`.
Search archives and read relevant sections only when a task needs history.
At the start or end of each workday, refresh the current dated entry using all
of these headings, replacing stale details while preserving unresolved work:

1. `Status`
2. `Previous-day carry-over`
3. `Today's objective`
4. `Completed work`
5. `Code/data/service changes`
6. `Verification evidence`
7. `Known issues and risks`
8. `Next ordered tasks`
9. `Restrictions for the next session`

`Previous-day carry-over` must contain a self-contained summary of the prior
day's completed work and unresolved items, not only a link to an older section.
Keep detailed subject documents such as `docs/sgap.md`, but record their outcome
and next action in the current handoff. Aim to keep the current handoff within
200 lines. When history must be retained, archive the outgoing handoff under
`docs/archive/` and link it from the current file; do not require reading the
archive at session start. Never include secrets.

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
  and PostgreSQL writes. The global backend-only restriction above applies.
- Calculate longitudinal TTC from physical bumper clearance:
  `leader_front_position_m - leader_length_m - ego_front_position_m`, divided
  by positive closing speed. Do not subtract SUMO `minGap`.
- Decision recorded 2026-09-12: calculated traffic and safety results are
  current-state data, not an accumulating version history. Each Processing Run
  keeps at most one TTC, conflict, PET, PPET, SGAP, TGAP, DRAC, MDRAC, BR, and
  traffic result. A recalculation transactionally replaces the current rows,
  writes the new result directly to PostgreSQL, and rolls back to the previous
  working result if publication fails. Compatibility `version` columns remain
  fixed at 1; do not reintroduce `max(version)+1`, supersession chains, or copy
  conflict events solely to publish another calculation version.
- Decision recorded 2026-09-12: calibrated tracking `bottom_center` is the raw
  detection anchor and must be retained for lineage and QA. Safety geometry uses
  persisted canonical `center_x_m/center_y_m/safety_heading_rad`, derived from
  that anchor using reliable motion, physically bounded yaw, and half vehicle
  length. Stopped-position jitter must never rotate an OBB, and future path
  interpolation must not introduce an instantaneous heading change. TTC OBB and
  Conflict Point must both read the same vehicle-pose fields. Preserve the raw
  continuous TTC solver value, but interval-censor any value below the video's
  physical observation interval instead of presenting millisecond false
  precision. Group one vehicle-pair interaction across temporary TTC-negative
  gaps while both vehicles remain continuously observed and physically engaged;
  split only on disengagement, lost continuity, or a distinct conflict region.
  TTC predicted position and observed Conflict Point are
  separate database fields; geometry publication must never overwrite or clear
  the TTC prediction. Keep the declared 1.0 m observed-path rule unless the user
  explicitly changes it, and record the full distance distribution rather than
  tuning a threshold to obtain a desired count. Do not map PET validity directly
  to Conflict Points. Do not modify the frontend for Conflict Point work.

The frontend originated as a Base44 prototype, but Base44 is no longer an
allowed runtime, development, or deployment path. Production authentication,
Site data, uploads, configuration, and all future deployment use only the local
FastAPI/PostgreSQL/Nginx architecture.
