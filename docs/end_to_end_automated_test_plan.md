# SSAS Site-to-Report Automated Test Plan

## Purpose

Define a repeatable test of the local SSAS workflow from Site creation through
video upload, Calibration, tracking, verification, analysis, and report
publication. This document is a plan; it does not itself run tests or change
application behavior.

## Scope and boundaries

The target is the canonical local stack in `/var/www/ssas`: FastAPI,
PostgreSQL, the Calibration Worker, the durable analysis queue and Worker, and
the report artifact API. Do not target ai-system1 or another deployment unless
the user explicitly selects it for a separate run.

The end-to-end path is:

1. Create a Site and its Camera.
2. Upload a source video and create its Project.
3. Submit Calibration control points and wait for the Calibration Worker.
4. Start analysis through the Project API and wait for the durable analysis
   Worker, including `track_oc.py`, `verify.py`, traffic and safety analysis.
5. Retrieve and check the published HTML, DOCX, and PDF reports.

The test must exercise existing route membership and role checks. Local API
programs use `tests/api_client.py` and `tests/api_test_runtime.py`; username
identity is overridden only in the in-process test app. Do not add an auth
bypass to the deployed API.

## Test layers

| Layer | Runs automatically in pytest | Purpose |
|---|---:|---|
| Pure unit and parser tests | Yes | Check metadata parsing, Calibration payload validation, status transitions, track qualification, speed summaries, and report formatting with deterministic inputs. |
| API contract tests | Yes, against an isolated test database/app | Check request and response schemas, access control, expected HTTP status codes, conflict handling, and transaction outcomes without launching the video pipeline. |
| Worker-stage integration tests | Yes, only with an isolated database and generated small fixtures | Check Calibration publication and selected stage input/output contracts. Keep real YOLO/GPU analysis out of the default fast suite. |
| Full Site-to-Report run | No; manual opt-in program | Exercise the real upload, Calibration Worker, durable analysis queue, analysis Worker, and report download path. It writes persistent test data and runs model inference. |

Never collect a live mutation program as a pytest test. Live API programs must
not hide failures with transaction rollback, restoration, or automatic retry.

## End-to-end fixture and isolation

- Use a dedicated local test workspace and an existing active test account with
  the role required by each operation. Supply `--user` at runtime.
- Supply the fixture video path, unique Site name, and any Calibration control
  points through explicit command-line arguments or a runtime fixture file.
  Do not put a real Site name, Project name, UUID, media path, or geometry in a
  shared default.
- Use a short, deterministic video fixture with known dimensions, frame rate,
  duration, and visible motor-vehicle movement. Calibration points must map
  the fixture's road area to a valid geographic quadrilateral. Keep media
  outside the application source tree.
- Run against a dedicated test database and test data root. Confirm the API and
  both Workers use those targets before beginning. A test must stop before any
  write if the selected account, workspace, fixture, database, or data root is
  ambiguous.
- Do not automatically delete the generated Site, Project, Run, or artifacts.
  Retain IDs and results for diagnosis. Any cleanup or Site deletion is a
  separate, explicitly targeted operation against the dedicated test Site.

## Planned executable programs

Implement these as standalone programs under `tests/`, separate from pytest
collection. Reuse the existing API client/runtime helpers and accept targets
at runtime.

1. `api_site_create_upload.py`: create one uniquely named test Site, upload the
   supplied video, then check Site, Camera, Project, video metadata, source
   artifact, and thumbnail through API responses.
2. `api_project_calibration.py`: submit the supplied eight control points with
   the current ETag, retain the returned Calibration job ID, poll that same job
   without resubmitting, and check `completed`, active Calibration, ready
   aerialdata, positive row count, and the aerial map artifact.
3. `api_site_to_report.py`: orchestrate one new Site-to-Report run by invoking
   the preceding API operations or their shared functions, queue exactly one
   analysis job, and poll the returned job ID. It must not retry a failed HTTP
   mutation or silently create a replacement Site/Run.

If consolidating the programs into one orchestrator, keep the same stage
boundaries, IDs, and failure evidence in its JSON output. The existing
`tests/api_project_analysis_report.py` covers only an existing Project through
analysis and report; it does not cover Site creation, upload, or Calibration.

## Assertions by stage

### 1. Site creation

- `POST /api/sites` returns `201` and one Site with the requested unique name.
- The Site has a Camera and is visible to the creating workspace member.
- A user without Site creation rights receives the expected denial; no Site is
  created for the denied request.

### 2. Video upload and Project creation

- Upload through `PUT /api/sites/{site_id}/project-video?filename=...` using the
  real HTTP request shape and fixture bytes.
- The API returns `201`, nonzero size, checksum, video metadata, Project ID,
  video asset ID, and a draft Calibration when this Camera has none.
- Confirm the Project references the Site's Camera Calibration and the source
  artifact is available.
- Check unsupported extensions, empty bodies, and undecodable video return a
  client error and leave no available source artifact or partial media file.

### 3. Calibration

- `GET /api/projects/{project_id}/calibration` returns the current ETag and
  draft state.
- Invalid, duplicate, or out-of-range control points are rejected before a
  job is queued. Missing or stale `If-Match` is rejected.
- A valid request queues one job. Poll `GET /api/calibration-jobs/{job_id}`
  until terminal status; do not issue another PUT while it is active.
- On success, check Calibration is active, ETag changed, aerialdata dataset is
  ready with rows, and the aerial map artifact is available.
- Check that an analysis request before Calibration is ready returns `409`.
- Product rule: one Site/Camera has one shared Calibration; after it is set,
  the normal frontend flow must not offer a second edit. Test this UI rule only
  through a browser test if/when frontend testing is authorized; do not infer it
  from a backend-only API test.

### 4. Tracking and verification

- Start analysis only through `POST /api/projects/{project_id}/analysis`.
- Confirm one queued Run and Analysis Job, then poll the returned job ID; on
  timeout, resume observation by job ID rather than posting again.
- Check `track_oc` and `verify` each reach their expected terminal stage and
  produce observations, normalized tracks, and identity lineage for the Run.
- Check flags, direction, physical timestamps, and coordinates meet the input
  contract used by downstream traffic/safety stages. A succeeded stage alone
  does not establish numeric correctness.

### 5. Analysis and report

- Require the analysis job to be `succeeded`; the Run must be `qa_required`,
  current on the Project, and have no pending Run. Do not mark it approved in
  the test.
- Check every required stage has succeeded or was explicitly skipped, including
  physical time, physical kinematics, traffic, TTC and other safety metrics,
  descriptions, report generation, manifest, and pipeline audit.
- Check traffic API values are internally consistent: m/s and km/h conversion,
  pooled distance/time formula, effective trajectory population, and NULL
  availability behavior. Keep formal count-line volume separate from effective
  trajectory count.
- Check HTML, DOCX, and PDF artifacts are listed and downloadable by the
  authorized workspace member. Confirm the HTML/report data agrees with the
  Traffic API for running speed, effective volume, travel time, and delay
  availability.
- Compare safety summary values to deterministic fixture expectations where
  those expectations are defensible. Otherwise record the values and require
  a separate human numeric QA; do not treat successful stage status as proof
  that TTC/PET/PPET/SGAP/TGAP/DRAC/MDRAC/BR values are correct.

## Failure handling and evidence

- Stop on the first failed mutation or terminal worker failure. Preserve the
  exact request status/body, job ID, Run ID if returned, worker error summary,
  last stage statuses, and artifact IDs. Redact credentials and secret values.
- Distinguish API failure, queue/lease failure, Calibration failure, tracking
  or verification failure, downstream calculation failure, and report failure.
- Emit one JSON result with `passed`, stage, exact target names supplied at
  runtime, returned IDs, checks, and failure location. Exit `0` only when every
  planned assertion passes; otherwise exit nonzero.
- Do not automatically retry POST/PUT/DELETE. For queued work that times out,
  resume polling its returned job ID. A failed run requires diagnosis before a
  new run is created.

## Rollout order and acceptance

1. Add/extend deterministic unit tests for each stage contract and calculation.
2. Run the ordinary offline pytest suite against isolated fixtures.
3. Add isolated API contract tests for Site, upload, Calibration, queue, and
   report route behavior.
4. Add worker integration coverage for Calibration publication and stage
   outputs, without adding video inference to default pytest.
5. Implement the opt-in Site-to-Report program and its JSON evidence.
6. Run it once against the dedicated local test workspace/database/data root.
7. Review retained Site/Project/Run state and report artifacts before adopting
   the plan for ai-system1 or another deployment.

Acceptance requires a single traceable Site → Project → Calibration → Run →
Analysis Job → report chain, all required artifacts downloadable, API and
report values consistent, and no production or unrelated Site data touched.

## Current coverage gap

The local `tests/api_project_analysis_report.py` can validate an existing
Project through full analysis and report publication. Existing unit and API
tests cover selected metadata, Calibration validation, jobs, stages, and
artifacts. There is not yet one automated test program covering Site creation,
video upload, Calibration Worker completion, full analysis, and report download
as a single lifecycle. No tests were implemented or executed while authoring
this plan.
