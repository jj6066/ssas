# AI-SSAS single-project deployment

`/var/www/ssas` is the only canonical application and source root. The former
`aerialdata8` checkout is retained only as a rollback source snapshot and is
not read by either production service or any canonical deployment command.

The single project is organized by responsibility:

```text
/var/www/ssas/
├── frontend/       # Vite source and the Nginx-served dist directory
├── backend/        # FastAPI application package
├── aerialdata/     # SSAS backend analysis modules, weights, and runtime configs
├── workers/        # durable background analysis worker and health checks
├── tests/          # backend and analysis regression tests
├── migrations/     # PostgreSQL migrations
├── deploy/         # installed Nginx and systemd source configs
└── .env/           # secrets; never served or synchronized by deployment
```

Large input and generated artifacts remain under the database-configured
`<root_path>/trans/<casename>` tree. They are not copied into the web root.

The API currently uses `/opt/ssas-api/.venv` for its small web dependency set,
but its working directory and Python import path point to this integrated tree.
Analysis commands use `/home/eric/anaconda3/envs/earth/bin/python` until a
separately validated GPU worker environment is provisioned. Long-running
analysis must not execute inside an HTTP request. The enabled
`ssas-analysis-worker.service` claims durable `core.analysis_job` rows and
invokes `run_full_analysis(run_id)`.

Validate the installed analysis runtime with:

```bash
/home/eric/anaconda3/envs/earth/bin/python \
  /var/www/ssas/workers/analysis_healthcheck.py
```

Runtime configuration is loaded only from `/etc/ssas`. In particular, the
analysis worker reads `/etc/ssas/ssas-worker.env` and has no dependency on an
external development checkout.

Run the consolidated source, unit, and runtime checks with:

```bash
/var/www/ssas/deploy/ssas-backend.sh --verify
```

Validate and build the browser application separately:

```bash
cd /var/www/ssas/frontend
npm run lint
npm run typecheck
npm run build
```

`npm run typecheck` has documented baseline JSX inference failures; do not
disable the check to conceal them. Nginx serves only the resulting
`frontend/dist/`.

Run HLS is written under `/var/lib/nginx/hls/<casename>/<run_id>/`. HTTP
development defaults to the local streaming server on port 8088. HTTPS uses
the current origin and the Nginx `/hls/` location by default;
`VITE_STREAM_ORIGIN` remains an optional explicit override. Authorized non-HLS
Run outputs are listed by `/api/runs/{run_id}/artifacts`.

After reviewing the staged files, activate the new service paths with:

```bash
sudo /var/www/ssas/deploy/activate-integrated-layout.sh
```

The activation script backs up the current Nginx and systemd units, validates
Nginx before restart, checks the API health endpoint, and restores the prior
configuration automatically if activation fails.

Source edits do not change already running Python processes. After backend
source changes, an administrator must restart the affected local service and
verify `/api/health`, the OpenAPI route set, and the worker healthcheck. Consult
`docs/CODEX_HANDOFF.md` before service operations because it records pending
source-versus-live differences.
