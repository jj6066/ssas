# 台88線0K+900 tracking diagnosis — 2026-11-24

Scope: read-only source/database/video inspection and isolated synthetic reproduction.
No production code, configuration, services, or existing results were changed.
Database queries used `default_transaction_read_only=on`; no HTTP API was tested.

## Confirmed findings

- The site's latest project current run is `f6db5465-33e6-4932-9381-2a7f27ff588d`,
  18,000 frames at 10 FPS. Another project current run is
  `6e9bf2b7-d705-40b9-be7b-22b54b5b26f2`; the old handoff's
  `fd3e0535-58e4-45a8-9d57-50a9db58a6de` is not the latest run investigated here.
- Database model metadata and `full_analysis.py:tracking` both use `yolo26m.pt`,
  not the user's independently tested `yolo26x.pt`. Detection equivalence is unproven.
- Pipeline: YOLO → road mask → OC-SORT → StableIdPostprocessor deduplication/
  spatial reassignment → gap interpolation → verify split/merge → final flag IDs.
  `verified_tracking_video` replaces the preview with final valid flag IDs.
  Thus neither persisted raw_track_id nor final displayed ID is the original OC-SORT ID.
- `register_duplicate_aliases` redirects a duplicate raw ID to another live stable ID.
  Single-frame containment >=0.70 is sufficient for deduplication; separation later
  does not restore original ownership. Existing code can swap stable IDs with perfect
  raw identity continuity (reproduction below).
- Latest run verify metadata: 8,747 input IDs, 15,160 teleport splits, 668 accepted
  vehicles, 23,578 accepted rows out of 88,735 input rows. These are pipeline statistics,
  not ground-truth ID-switch counts or a validated physical vehicle count.
- Current carlist source_kind counts: detected 45,107; interpolated 46,698; merged 3,494.
  These are post-pipeline rows and differ from verify input totals.
- Positive-confidence consecutive rows for raw_track_id 6111 at frames 12690→12691
  move from (454,483) to (281,547): 184.5 image pixels and 6.45 stored ground meters.
  Other large jumps exist. The source images also show substantial actual movement;
  this example alone does not establish an identity switch.
- Final preview at those frames shows final ID493 then no accepted box for that car.
  verify uses frame_delta/fps and a 30 m/s maximum to split trajectories. Consequently,
  apparent speed jumps can remove/split output even when detection exists.

## Reproduced postprocessor identity swap

Using the existing StableIdPostprocessor, identity x/y maps of size 300, class 2:

1. Frame0 boxes A=[20,20,60,80], B=[65,20,105,80], raw IDs [101,202]
   produce stable IDs [1,2].
2. Frame1 boxes A=[30,20,80,80], B=[40,25,75,75], scores [.9,.8]:
   deduplicate keeps A, aliases (202,101). Update A then register aliases as production does.
3. Frame2 boxes return to their initial positions, detection order [B,A], raw IDs [202,101].
   Output is [1,2], whereas continuity requires [2,1]. Both vehicles exchanged stable IDs.

Synthetic values define an isolated reproduction, not deployment parameters or a
case-specific default. This establishes a code failure mode, not its frequency in this video.

## Other risks requiring controlled comparison

- Spatial matching uses grid-based fixed gates, assumes 3 cm scale and road y-axis;
  this run is 3 cm, so a scale mismatch is not established here.
- Current shared OC-SORT YAML describes an 18 FPS Shixian camera; this run is 10 FPS.
  Fixed frame windows need evaluation, not unapproved threshold adjustment.
- Raw detection boxes, original OC-SORT identities and stable identities are not all
  retained together in final carlist; current outputs cannot attribute every switch.
- Kalman tracker boxes, detector boxes, gap interpolation and verify identities must
  be compared separately. No YOLO inference rerun or tracker replacement was performed.

## Proposed next work — requires explicit direction

First create an isolated short-clip comparison using the same saved detections for
raw OC-SORT and the existing postprocessor. Retain per-frame detection index, raw ID,
stable ID, duplicate aliases, bbox and assignment decisions; write only experiment
artifacts, not production carlist or existing previews. Compare m/x detector outputs
separately so model changes do not confound tracker attribution.

Proposed backend fix: prevent one-frame duplicate suppression from transferring the
identity of two previously distinct live tracks. Add the reproduced separation/order
case as regression coverage, retaining valid duplicate-fragment recovery checks.
Affected area: aerialdata/track_oc.py and focused tests; downstream carlist, verify,
preview and safety results would change only if later reprocessed with separate approval.
No schema/API/auth/service change is needed for the minimal postprocessor fix.
Validation: synthetic ID continuity, actual occlusion/parallel-vehicle clip review,
comparison of raw/stable/final identities and missed tracks. Do not tune for desired counts.
