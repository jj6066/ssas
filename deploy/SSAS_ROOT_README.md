# AI-SSAS

`/var/www/ssas` is the single canonical AI-SSAS application tree. The former
`/home/eric/Projects/aerialdata8` checkout is not a runtime, service, or
deployment dependency after consolidation.

## Layout

```text
/var/www/ssas/
├── frontend/          React/Vite source and Nginx-served dist
├── backend/ssas_api/  FastAPI application
├── aerialdata/        SSAS analysis backend modules, models, and contracts
├── workers/           durable analysis worker and health checks
├── tests/             backend and analysis regression tests
├── migrations/        PostgreSQL migrations
├── deploy/            service, Nginx, audit, and publication tooling
└── docs/              architecture, methodology, and work logs
```

`aerialdata/` is a backend component of SSAS, not a separate application or
project. Runtime case data remains outside the source tree under the
database-configured `/home/eric/data/trans/<casename>/` hierarchy.

## Verification

```bash
/var/www/ssas/deploy/ssas-backend.sh --verify
cd /var/www/ssas/frontend
npm run lint
npm run typecheck  # documented JSX baseline failures remain
npm run build
```

The production services load only code and runtime configuration from the SSAS
tree plus `/etc/ssas`. Base44 is not part of development or deployment.

Project-video uploads create a durable `core.analysis_job`; the
`ssas-analysis-worker.service` calls the single `run_full_analysis(run_id)`
entry point. Run outputs are immutable, registered in `storage.artifact`, and
available through the authorized Run Artifact API. HLS is served separately on
port 8088 from `/var/lib/nginx/hls/<casename>/<run_id>/`.

Current operational status and any source-versus-live deployment difference
are recorded in [docs/CODEX_HANDOFF.md](docs/CODEX_HANDOFF.md). Documentation
classification and entry points are in [docs/README.md](docs/README.md).
