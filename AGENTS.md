# AGENTS.md

## Scope and controlled autonomy

- Experimental tracking clarification (2026-12-13): within the authorized road
  tracking task, independently develop, change algorithms/parameters, and verify
  experiments under `./test` without per-change confirmation. Keep case inputs
  and experimental parameters explicit. Use the fixed `test/` location and overwrite small revisions in place;
  retaining failed experiment versions is no longer required (2026-12-13 user direction). This permission does not extend to SSAS production source, services,
  data, deployment, or integration, which still require explicit direction.
- Within the user's explicitly authorized task, independently inspect evidence,
  implement the specified change, run relevant checks, and update the handoff.
  Do not repeatedly ask permission for steps already authorized.
- Finding a problem does not authorize fixing it. Algorithms, thresholds,
  architecture, existing workflows, API contracts, and scope remain user decisions.
- Before an unapproved backend change (source/API behavior, authentication or roles,
  schema/migrations, workers, services, production configuration), report the missing
  capability, proposed change, affected data/services, and verification method; wait
  for explicit direction for that change. Continue independent read-only diagnosis.
- Standing deployment authorization (2026-12-15): for future authorized SSAS
  production changes, deploy directly once the relevant tests and pre-deployment
  checks pass. Do not ask for separate deployment confirmation. Follow
  [Local operations](docs/OPERATIONS.md), verify the live release, and report
  the outcome. If a required check fails, withhold deployment and report the blocker.
- Keep releases within the authorized change. Exclude unrelated work and
  experiments under `./test`. Existing-data correction, recalculation, and
  remote synchronization still require explicit direction.

## Non-negotiable boundaries

- Backend-only (2026-09-12): do not edit `frontend/src`, `frontend/public`, or
  rebuild/replace/modify `frontend/dist`. Read-only inspection is allowed for API
  diagnosis. A necessary frontend fix requires new explicit direction for that change.
- Base44 is permanently prohibited: no CLI, SDK, sandbox, MCP, remote resources,
  previews, or deployment. Use the local FastAPI/PostgreSQL/Nginx/analysis stack.
- `/var/www/ssas` is the sole source tree. Never edit/deploy from
  `/home/eric/Projects/aerialdata8`; `aerialdata/` here is an SSAS backend component.
- New hardcoded values require explicit approval (2026-10-02). Case/site names,
  IDs, paths, geometry, video regions and selected frames must come from authoritative
  data or explicit configuration/arguments. Never substitute another case or move
  case literals into shared defaults. Existing approved calculation rules remain.
- `_systeminfo` is authoritative for `root_path` and `trans_directory`.
- Preserve `.env/`, case data, database data, and rollback backups. Never expose or
  commit secrets, or put credentials in commands, source, documentation, or summaries.
- Long video analysis uses `core.analysis_job` and the existing analysis worker,
  never a long-running HTTP request. Do not restore the retired chat proxy.
- Preserve current-result publication (`version=1`), canonical vehicle pose,
  physical bumper TTC without `minGap`, and the 1.0 m observed-path rule.
  Full mandatory calculation rules are linked below; do not tune rules for counts.

## Read only what the task needs

Read this file and `docs/CODEX_HANDOFF.md` completely before project changes.
Then read the applicable reference before work in that area:

| Task | Required reference |
| --- | --- |
| API implementation or testing | [API testing](docs/API_TESTING.md) |
| Traffic/safety calculation, geometry, result publication | [Calculation rules](docs/SAFETY_CALCULATION_RULES.md) |
| Runtime, environment, deployment, services | [Local operations](docs/OPERATIONS.md) |

- Search with `rg` first; read relevant sections, not whole directories or archives.
- Do not routinely read historical handoffs. Search history only for a specific
  unresolved question; read any applicable directory-level instructions.
- Keep one complete source for each rule; references and brief reminders may link
  to it. Existing task-specific documents remain useful when relevant.

## Work and verification

- Tracking visualization (2026-12-13): vehicle ID labels always use a red
  background, white text, and a white outer border. Apply this to future tracking
  renderers; this display rule does not authorize changes to frontend files.
- Establish the authorized outcome and affected files from the user's request and
  current evidence. Inspect existing changes; preserve unrelated work.
- Use focused changes and relevant regression checks. Each tested API needs an
  explicitly runnable HTTP test under `tests/`; follow the API reference above.
- Local API test identity uses `--user` / `--sitename` and in-process overrides only;
  never add a deployed authentication bypass or weaken membership/role checks.
- Do not hide failures with retries, restore workflows, disabled checks, or edited
  expectations. Preserve failed evidence and state verification limits.
- Broaden/repeat checks only when new changes, failures, or unresolved risks justify
  it. Documentation-only edits need document/link/diff checks, not service restarts.
- Report outcome, relevant verification, remaining limits, and next action concisely.
- Agent-created task files in `/tmp` may be removed without asking; resolve exact
  paths first and never delete unrelated temporary files.

## Current handoff maintenance

- After material implementation/deployment changes, update `docs/CODEX_HANDOFF.md`.
  At workday start/end refresh the dated entry; do not accumulate daily logs.
- Keep these nine headings: `Status`, `Previous-day carry-over`, `Today's objective`,
  `Completed work`, `Code/data/service changes`, `Verification evidence`,
  `Known issues and risks`, `Next ordered tasks`, `Restrictions for the next session`.
- Carry-over must summarize previous completed work and unresolved items without
  requiring archive reading. Distinguish today's checks from dated prior evidence.
- Keep current status, authorization, evidence locations, known failures, and ordered
  next actions. Mark actions needing new direction; a task list is not authorization.
- Aim for 70–100 lines and stay within 200. Put detail in topic documents; archive
  outgoing content when needed and link it. Never drop unresolved issues to save space.
