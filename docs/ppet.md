# PPET physical stable-pose specification

Last updated: 2026-09-13 Asia/Taipei

## Current result

- Processing Run: `09d5d9e4-a14c-4c9c-a748-b3ff396f0189`
- PPET analysis Run: `49412599-6c5f-46f3-92eb-9e2f08458982`
- Compatibility version: `1`
- Method: `physical-stable-vehicle-pose-path-obb-ppet-v3`
- Source Conflict: `75708802-444e-4808-aca1-75c96f72ac19`
- Source TTC: `a72a751f-ec32-40ea-b8c3-36eb41764e9b`
- Source PET: `4549b193-88ed-4c44-bfd3-b4913c6562f9`
- Physical kinematics: `2c769b75-2c67-4626-936f-7d9678428c32`
- Maximum PPET reporting threshold: 5.0 seconds
- Physical observation interval: 0.265487 seconds

PPET remains a project draft predictive surrogate metric. It is not a native
FHWA SSAM output and must not be presented as an observed collision.

Persistent artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-stable-pose-ppet/`.

## Definition

PPET uses the reference position selected by current PET. That position is a
TTC-predicted first-contact seed, not the separately published observed
Conflict Point. For every synchronized physical observation in the three
seconds before the first reconstructed PET occupancy, each participant is
projected at its current physical speed along its realized future path.

For each participant, the calculator determines the first future interval in
which its class-sized vehicle-center OBB contains the PET reference position.
If A is predicted to enter first and B second:

```text
PPET(t) = max(0, B predicted OBB entry - A predicted OBB exit)
event PPET = min(PPET(t))
```

The maximum prediction horizon is 10 seconds. A vehicle below 0.5 m/s is not
projected to a distant position. If its current OBB already contains the
reference position, stationary occupancy remains valid and can produce a
predicted occupancy overlap.

The future path shape is retrospective video geometry, while speed is fixed at
the selected observation. The model is therefore an offline counterfactual,
not an online forecast. It uses no SUMO device, lane, leader, route, or network
field.

## Stable pose and bounded yaw

Every starting pose reads persisted physical `center_x_m`, `center_y_m`,
`speed_mps`, and `safety_heading_rad`. Future position follows the realized
vehicle-center path. Future body heading is limited by both:

- the vehicle-class maximum yaw rate; and
- travelled distance divided by the class vehicle's minimum turn radius.

This is the same bounded-heading policy used by current TTC and DRAC/MDRAC. It
prevents a fast path lookup from rotating the OBB instantaneously to a later
observed heading.

## Independence from observed Conflict Point

PPET inherits only PET's TTC reference seed and PET occupancy timing. It does
not use observed Conflict Point validity, coordinates, path separation, or the
1.0 m closest-path tolerance.

- Current observed Conflict Point validity remains 11/40.
- Current PET occupancy applicability remains 39/40.
- Current PPET availability is 26/40.
- All PPET `path_separation_m` values are `NULL`.

Legacy PPET columns named `geometry_valid`, `effective_conflict`, and
`conflict_x_m/conflict_y_m` remain for schema compatibility. Their current
semantics are respectively source-PET reference-seed availability, that
availability plus non-rejected QA, and the PET-selected TTC reference seed.
They must not be interpreted as observed Conflict Point validation.

## Observation resolution

Each PPET sample retains its raw continuous model gap in `ppet_seconds` and
`raw_ppet_seconds`; this preserves the existing database formula constraint and
full audit trail. Samples below observation resolution carry the
`ppet_interval_censored` quality flag and are not the formal event result.

At event level, `raw_minimum_ppet_seconds` retains the model minimum. A positive
minimum below 0.265487 seconds is marked `ppet_interval_censored=true`, and the
formal `minimum_ppet_seconds` is stored at the observation-interval boundary.
Descriptions state that the value is below one physical observation interval
and do not claim millisecond precision. A modeled occupancy overlap remains the
valid PPET value zero and is not interval-censored.

## Published statistics

| Result | Count/value |
|---|---:|
| Source events / PPET rows | 40 |
| PPET values | 26 |
| `predicted_occupancy_overlap` | 19 |
| `computed` positive values | 7 |
| `insufficient_prediction` NULL | 13 |
| Source PET seed unavailable NULL | 1 |
| Positive interval-censored event values | 2 |
| PPET samples | 133 |
| Zero-valued samples | 81 |
| Sub-observation positive samples flagged | 19 |
| Non-NULL fabricated path separations | 0 |
| Formal minimum | 0 s |
| Formal median | 0 s |
| Formal mean | 0.257922 s |
| Formal maximum | 2.621250 s |
| Raw event mean | 0.249736 s |

All 26 values are at or below the configured 5-second reporting threshold.
The 19 event zeros and 81 sample zeros mean predicted OBB occupancy intervals
overlap under this model. They are explicitly QA-flagged and are not evidence
of real-world collisions.

The `geometry_invalid` applicability label on one row is retained only because
it is part of the existing database constraint. It means the source PET did
not provide a usable TTC reference seed; it does not mean the observed Conflict
Point failed or passed.

## Implementation and publication

- Calculator: `aerialdata/fhwa_ppet.py`
- Publisher: `aerialdata/publish_fhwa_ppet.py`
- Standalone rebuild: `aerialdata/rebuild_ppet.py`
- Automatic pipeline: `aerialdata/full_analysis.py`
- Descriptions: `aerialdata/metric_descriptions.py`
- Tests: `tests/test_fhwa_ppet.py`, `tests/test_full_analysis.py`,
  `tests/test_physical_safety.py`, and `tests/test_surrogate_routes.py`

`rebuild_ppet.py` verifies the current Conflict/TTC/PET IDs and signatures,
requires matching physical lineage, exports a fresh physical-kinematics CSV,
captures current per-event QA status, calculates PPET, and invokes the current-
state publisher. The publisher validates the source PET signature, current TTC
relationship, bounded-yaw and Conflict Point-independence declarations, event
and sample counts, raw/formal censoring consistency, and exact event-key set.

Publication is transactional. A new version-1 insert replaces the prior
current PPET, and any error or forced dry-run restores the prior working row.

## Verification evidence

- Focused calculator/lineage/pipeline/publisher tests: 28 passed.
- Complete backend/analysis suite: 335 passed.
- Analysis runtime healthcheck: passed.
- Initial forced-rollback publication: passed and left no PPET row.
- Committed PostgreSQL audit: exactly one succeeded version-1 PPET, 40 event
  rows, 26 values, 19 event zeros, 2 interval-censored event values, 133
  samples, 81 zero samples, 19 flagged sub-observation samples, 40
  descriptions, and no non-NULL PPET path separation.
- Post-commit replacement dry-run restored PPET ID
  `49412599-6c5f-46f3-92eb-9e2f08458982` and exactly one current row.
- An independent implementation that did not import production PPET functions
  reconstructed all 40 event outcomes and all 133 samples, matched all 26
  values, 19 event zeros, 2 censored values, and 14 NULLs, and verified 266
  participant projected-occupancy intervals.
- Source counts remained Conflict Point 11/40 valid and PET 39/40 applicable.
- No frontend source, public asset, generated distribution, TTC, Conflict
  geometry, PET, SGAP, TGAP, DRAC, or MDRAC result was changed.
