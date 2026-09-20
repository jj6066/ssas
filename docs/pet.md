# PET physical-time vehicle-center specification

Last updated: 2026-09-13 Asia/Taipei

## Current result

- Processing Run: `09d5d9e4-a14c-4c9c-a748-b3ff396f0189`
- PET analysis Run: `4549b193-88ed-4c44-bfd3-b4913c6562f9`
- Compatibility version: `1`
- Method: `fhwa-ssam-physical-vehicle-center-observed-obb-occupancy-pet-v3`
- Source Conflict: `75708802-444e-4808-aca1-75c96f72ac19`
- Source TTC: `a72a751f-ec32-40ea-b8c3-36eb41764e9b`
- Physical kinematics: `2c769b75-2c67-4626-936f-7d9678428c32`
- Maximum PET window: 5.0 seconds
- Physical observation interval used for reporting: 0.265487 seconds

Persistent artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-pet-v3/`.

## Definition

For every sample in a current TTC interaction, the calculator uses the TTC-
predicted first-contact position only as a PET reference seed. It reconstructs
when each participant's oriented body occupies that position from persisted
physical-time `center_x_m`, `center_y_m`, and `safety_heading_rad` values. The
candidate PET is:

```text
max(0, subsequent OBB entry time - first OBB exit time)
```

The event PET is the minimum candidate across all TTC samples in that
interaction. A zero value means the two reconstructed OBB occupancy intervals
overlap. It is a model/QA result and must not be described as proof of a real-
world collision.

The calculator uses class vehicle dimensions, physical time, stable persisted
heading, and vehicle-center positions. It does not use SUMO, lane/network
fields, normalized bottom-center coordinates, or the Conflict Point 1.0 m
tolerance.

## PET and Conflict Point are independent

PET occupancy applicability does not validate or invalidate the observed
Conflict Point. In particular:

- The current observed Conflict Point result has 11 valid locations out of 40.
- PET has 39 applicable occupancy reconstructions out of 40.
- The 39 PET values must never be displayed or counted as 39 valid Conflict
  Points.
- `path_separation_m` is `NULL` for every PET row because PET does not calculate
  the observed two-path closest separation.
- The PET reference coordinates remain in legacy database columns
  `conflict_x_m/conflict_y_m`, but their declared semantics are
  `ttc_predicted_contact_seed`, not observed Conflict Point coordinates.

The legacy PET table also retains columns named `geometry_valid` and
`effective_conflict`. For schema compatibility only, the current publisher uses
them as PET OBB-occupancy applicability and PET applicability plus a non-
rejected source QA snapshot. The FastAPI conflict-review path no longer reads
either column when determining Conflict Point validity; it reads only the
published `conflict_point_geometry` from the current Conflict analysis, with
the existing legacy geometry fallback when no published result exists.

## Observation resolution

The raw continuous interpolation result is retained as `raw_pet_seconds` in
the result artifact and calculation inputs. A positive raw value below the
video's 0.265487-second physical observation interval is marked
`pet_interval_censored=true` and the formal `pet_seconds` is stored at the
interval boundary. Descriptions state that the result is below one observation
interval and do not claim millisecond precision.

PET zero is different: it denotes overlapping reconstructed occupancy
intervals and remains the valid formal value zero rather than being censored.
PET `NULL` also remains distinct from zero.

## Published statistics

| Result | Count/value |
|---|---:|
| TTC interactions / PET rows | 40 |
| PET values | 39 |
| `computed` | 10 |
| `overlapping_occupancy` | 29 |
| PET not applicable | 1 |
| Positive interval-censored PET | 6 |
| Non-NULL fabricated path separations | 0 |
| Formal minimum | 0 s |
| Formal median | 0 s |
| Formal mean | 0.134194 s |
| Formal maximum | 1.690000 s |
| Raw mean | 0.105721 s |

All 40 source events currently have `needs_review` QA status. Their PET rows
preserve that snapshot. The single `geometry_invalid` applicability value is a
legacy schema label meaning that the two physical-time OBB trajectories did
not both occupy any evaluated TTC reference seed; it does not describe the
observed Conflict Point stage.

## Implementation and publication

- Calculator: `aerialdata/fhwa_pet.py`
- Publisher: `aerialdata/publish_fhwa_pet.py`
- Standalone current-result rebuild: `aerialdata/rebuild_pet.py`
- API Conflict Point/PET decoupling: `backend/ssas_api/conflict_routes.py`
- Automatic pipeline: `aerialdata/full_analysis.py`
- Focused tests: `tests/test_fhwa_pet.py`, `tests/test_conflict_routes.py`, and
  `tests/test_full_analysis.py`

`rebuild_pet.py` exports a fresh physical-kinematics CSV, requires matching
physical lineage across that export, current TTC, and current Conflict, checks
that TTC event keys exactly match current Conflict event keys, snapshots each
event's current QA status, and uses the current-state publisher. Publication is
transactional: inserting PET version 1 replaces the prior current PET and
dependent PPET; any error or forced dry-run rolls the complete replacement
back.

## Verification evidence

- Focused tests before publication: 34 passed.
- Complete backend/analysis suite: 333 passed.
- Analysis runtime healthcheck: passed.
- Initial forced-rollback publication: passed and left no PET row.
- Committed audit: exactly one succeeded PET analysis, version 1, with 40 rows,
  39 values, 29 zeros, 6 interval-censored values, and no non-NULL PET path
  separation.
- Post-commit replacement dry-run restored PET ID
  `4549b193-88ed-4c44-bfd3-b4913c6562f9` and exactly one current row.
- An independent reconstruction, which did not import the production PET
  functions, matched all 40 event outcomes, all 39 values, all 6 censored
  values, all 29 zeros, and verified 78 selected participant occupancy
  intervals.
- Database audit confirmed that Conflict Point remains 11/40 valid while PET
  remains 39/40 applicable.
- No frontend source, public asset, generated distribution, TTC, Conflict
  geometry, SGAP, TGAP, DRAC, or MDRAC result was changed.
