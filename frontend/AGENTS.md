# AGENTS.md

## Scope and source of truth

- This directory is the local SSAS React/Vite frontend. It is not a Base44
  project and must not use Base44 CLI, SDK, sandbox, MCP, previews, deployment,
  hosted entities, or remote resources.
- `/var/www/ssas` is the only canonical source tree. Read the root
  `AGENTS.md` and `docs/CODEX_HANDOFF.md` before making changes; their backend
  change-control, security, deployment, and handoff rules also apply here.
- Edit `src/` and `public/`, never generated `dist/` files directly. Nginx
  serves only `frontend/dist/`.

## Local architecture

- Browser requests use same-origin `/api`; Vite proxies it to the local
  FastAPI service during development and Nginx proxies it in production.
- Authentication uses the server-managed HttpOnly `ssas_session` cookie. Do
  not add bearer-token storage or expose secrets to browser code.
- PostgreSQL/API data is authoritative. Do not add fixed Site, Project, Run,
  traffic, conflict, metric, report, recommendation, or download fallback
  data. Empty/loading/error states must remain honest. The explicitly labeled
  public homepage demo media is separate from authenticated analysis results.
- Prefer an HLS Artifact's API-provided, validated `stream_path`. Tracking may
  retain its standard per-Run fallback through `src/lib/runStreams.js`. Aerial
  playback must use only the `aerial_replay_hls.stream_path` returned by the
  Run Artifact API; when it is absent, show an honest unpublished state and do
  not infer `/hls/{casename}/{run_id}/aerial/index.m3u8`. HTTP tracking fallback
  defaults to the current host on port 8088. HTTPS defaults to the current
  origin so the Nginx `/hls/` location remains same-origin;
  `VITE_STREAM_ORIGIN` is an optional explicit override.
- Run downloads come from `GET /api/runs/{run_id}/artifacts` and each returned
  `content_url`. The result player prefers the latest matching HLS Artifact,
  then the standard Run HLS URL. Result playback accepts HLS only; downloadable
  MP4 Artifacts are not stream fallbacks. Do not add
  case-specific names, legacy filename suffixes, or sample-media fallbacks.
  HLS remains on the streaming server and is not downloaded through the
  Artifact content API. Pass the API-provided aerial HLS `stream_path` directly
  to the player as a relative URL; the frontend must not reconstruct or prefix
  its casename, Run ID, or filename. An Artifact API failure must remain
  distinguishable from a successful response with no aerial Artifact.

## Development and verification

```bash
npm ci
npm run dev
npm run lint
npm run typecheck
npm run build
```

`npm run typecheck` has documented baseline JSX inference failures. Do not
disable checks or weaken configuration to hide them. A frontend change is not
deployed until `npm run build` updates `dist/` and the Nginx-served bundle is
verified.

If a requested frontend feature needs a new or changed FastAPI endpoint,
authorization rule, PostgreSQL structure, worker behavior, service, or Nginx
configuration, stop at an honest frontend proposal and report the specific
backend requirement as required by the root `AGENTS.md`.

## UI presentation preference (2026-11-16)

- Keep pages within one desktop viewport whenever practical. Avoid unnecessary
  explanatory copy and oversized spacing. Allow scrolling when content or small
  screens require it; do not clip controls or impair readability to force a fit.
