# Offline tracking experiments

This directory is isolated from the production pipeline. `tarj.py` runs new
inference as described below; the original replay reads saved
YOLO detection labels and the installed OC-SORT implementation. It does not run
YOLO, import the application pipeline, connect to PostgreSQL, publish results,
change tracker settings, or restart services. Experiment data use new subdirectories of this directory; existing experiments
are never overwritten. Per user direction on 2026-12-10, deliver generated review
videos under `/home/eric` using explicit output arguments.

## Video → YOLO → OC-SORT → pixel verify (`tarj.py`)

```bash
/home/eric/anaconda3/envs/earth/bin/python -s test/tarj.py /path/to/video.mp4 \
  --model aerialdata/yolo26m.pt --output test/results/my-video --device 0
```

The video and model must be existing local files. `-s` isolates the analysis
environment from conflicting user-site Torch packages. With no `--output`, a
new `test/results/<video-stem>-tarj` directory is used; existing output is refused.
Use `--max-frames N` for an explicit first-N-frame smoke test, `--device cpu` for
CPU, or `--no-video` to omit the second rendering pass. No database credentials,
calibration, ROI, registration, OCR or physical speed calculation are involved.

The tracker uses the existing `aerialdata/road_ocsort.yaml`; confidence/IoU retain
the tracking CLI's 0.10/0.45 defaults. Explicit NMS runs before OC-SORT because
YOLO26 end-to-end output bypasses Ultralytics' ordinary IoU NMS. Higher-confidence
boxes suppress overlapping boxes above `--iou`; car/bus/truck share verify's
motor-vehicle group, motorcycles and other individual classes remain separate.
All pre-NMS detections, suppression winners and IoUs are kept in `nms_audit.csv`
and SQLite. `--classes` optionally restricts detection;
otherwise all detected classes are retained. Pixel verify retains motor-vehicle
classes using the production verifier's class grouping and minimum-observation
default (6). It splits raw tracks at gaps over one video second or displacement
over the existing image-continuation limit (1.5 mean box heights), then uses the
existing image-space continuation helper and unambiguous one-to-one selection
to join short interruptions. Link ranking is image prediction error / box height.
This is an experimental image-only adaptation, not the production metric verify:
no metre-based speed, quarter-road-length, aerial-boundary or metric/appearance
matching gates are applied. No interpolated observations are created.

Outputs:

- `verified.mp4`: H.264/yuv420p/faststart, generated with FFmpeg; actual retained
  YOLO boxes, final ID and raw OC-SORT ID; yellow boxes are
  unassigned/rejected observations, green boxes have a verified ID.
- `detections.csv`: all detections, confidence, original/tracker boxes and IDs.
- `identity.csv`: raw-ID segments, final IDs and rejection reasons.
- `trajectories.csv`: per-frame bottom-center pixel coordinates and media time.
- `tracks.csv`: first/last frames, observed span, pixel path and gap time.
  Path and paired time include adjacent observed frames only, never cross gaps.
- `tracks.sqlite3`, `tracker.yaml`, `summary.json`: local evidence and parameters;
  failed runs retain outputs and a failed summary rather than overwriting results.
- `verified-mp4v.mp4`: retained OpenCV intermediate; use `verified.mp4` for playback.

Times are frame index / container FPS, not verified physical time. Perspective
makes pixel distances unsuitable for interpreting km/h. IDs are independent of
production IDs. Full-frame inference also includes the opposite carriageway.

Checks: `python -s test/check_tarj.py` (8 cases, including NMS). On 2026-12-10, an explicit
80-frame YOLO26m/CUDA smoke run produced 51 segments, 2 links and 45 retained
tracks in `results/tarj-smoke-20261210`; this is not a full-video identity QA.
That initial run predates explicit NMS. The corrected full `kao1.mp4` run is in
`results/kao1-tarj-iou-20261210`: 611 frames, 42,108 pre-NMS detections,
8,372 suppressed, 33,736 retained, 210 verified IDs. All-frame NMS postconditions,
audit counts, unique per-frame IDs and complete H.264 decode passed. These checks
do not establish recall or physical vehicle identity accuracy.

## Run

Use the analysis Python environment. All case inputs are explicit arguments:

```bash
/home/eric/anaconda3/envs/earth/bin/python test/replay_saved_detections.py \
  --labels /home/eric/runs/detect/output/vehicle_detection/labels \
  --prefix '01_台88_000K+900_東向_CCTV-38-0880-000-002' \
  --video '/home/eric/runs/detect/output/vehicle_detection/01_台88_000K+900_東向_CCTV-38-0880-000-002.avi' \
  --tracker aerialdata/road_ocsort.yaml \
  --label-offset 1 --missing-labels empty \
  --output test/results/ocsort-yolo26x-baseline-new \
  --top 3 --preview-radius 10
```

`--label-offset 1` means label `_1.txt` corresponds to zero-based video frame 0.
Labels must contain `class cx cy width height confidence`, normalized coordinates.
Missing files fail by default. `--missing-labels empty` explicitly treats them as
zero detections and still advances the tracker. Missing indices are recorded.
An optional `--end-frame N` processes frames 0 through N-1; it does not jump into
an interval with an uninitialized tracker. No detections are filtered or recreated.

`--top` controls how many review events to keep per ranking; `--preview-radius`
controls the context on each side. Neither changes tracker association rules.
Video dimensions/FPS come from the reference video; filenames are sorted by their
numeric frame index. Already annotated detection video can be used for review,
but labels alone drive tracking. Saved detection filters cannot be undone.

## Outputs

- `observations.csv`: each detection, original confidence/box, OC-SORT ID and
  Kalman output box, including unassigned detections. Detection index is retained.
- `frames.csv`: frame counts, new/resumed IDs, missing labels and media time.
- `tracks.csv`: observation count, frame span and gaps per emitted OC-SORT ID.
- `summary.json`: inputs, missing frames, hashes, installed version/configuration,
  aggregate diagnostics and limitations.
- `ranked_events.json`: largest box-coordinate errors and displacement relative
  to detection height. These are review candidates, not ground-truth ID switches.
- `previews/`: MP4 context clips and center-frame JPEGs. Yellow = saved detection;
  green = OC-SORT Kalman box/ID. Existing labels on the input video remain visible.

The four-coordinate box error is Euclidean distance between `[x1,y1,x2,y2]`
vectors, not center displacement or ground speed. Large motion across an ID's gap
may be true motion, a resumed ID, or an identity error; inspect the images.
OC-SORT IDs are not physical vehicle counts. The baseline includes off-road
objects and does not apply the production road mask, StableIdPostprocessor,
gap interpolation, verify splitting/merging, or final display IDs.

## Verification

```bash
/home/eric/anaconda3/envs/earth/bin/python test/check_saved_detection_replay.py
```

Five checks cover normalized coordinates/confidence, missing-frame behavior,
rejection of absent confidence, index mapping under reordered detections and
tracker advancement on empty frames.

## 2026-11-24 baseline outcome

Result directory: `results/ocsort-yolo26x-baseline/`.
18,000 frames / 10 FPS; 227,082 saved detections; 12 absent label files explicitly
handled as empty. 173,865 detections received emitted tracker IDs, with 4,504
unique emitted IDs. This is not a recall metric or vehicle count.

The 99th percentile four-coordinate box error is 60.28 px; maximum 436.37 px.
At zero-based frame 11706, detection width is 227.50 px while the matched
OC-SORT output width is 841.19 px. Review `previews/event-11706.jpg` and MP4.
ID32494 appears on a left-carriageway vehicle at frame11700 and is assigned to a
right-carriageway vehicle at frame11706; review both clips. This is a concrete
candidate identity transfer with a distorted tracker box, independent of the
production stable-ID postprocessor. Exact internal cause is not yet established.

The user identified the source as internet highway-camera recording with jumps.
This replay preserves every media frame, does not smooth/remove jumps, and does
not infer actual camera refresh intervals from container FPS. Comparisons must
hold the saved detections fixed. Do not compare raw ID counts directly against
production statistics, which use a different model and additional filtering.

## Selected target appearance tracking (experimental)

`target_reid.py` selects the **first saved detection** of `--raw-id` as its immutable
identity seed. OSNet features and image motion associate later detections regardless
of their OC-SORT ID. Reacquisition requires consecutive evidence; ambiguous/missing
frames stay LOST. Yellow trails connect observed consecutive frames only.
This follows the initial person crop, which can include two riders; it is not a
validated vehicle identity model. No physical calibration or main SSAS changes.

Example using the user-specified OC12 and already processed kao1:
```bash
/home/eric/anaconda3/envs/earth/bin/python -s test/target_reid.py \
  --result test/results/kao1-tarj-iou-20261210 --raw-id 12 \
  --model-source test/vendor/osnet/osnet.py \
  --weights test/vendor/osnet/osnet_x1_0_msmt17.pth \
  --config test/target_reid_experiment.json \
  --output test/results/kao1-oc12-new
```
Output must be a new directory. It contains H.264 target.mp4, target.csv
(pixel boxes/media seconds/states), candidate scores, seed crop, model hashes,
features and summary. Optional `--feature-cache <previous-output>` checks model
and detection hashes before reusing features. Parameters are explicit experimental
configuration, not production settings; prediction_horizon_seconds caps uncertainty
growth, not the motion extrapolation.

Checks: `python -s test/check_target_reid.py` (5 synthetic association regressions).
2026-12-10 full run: `results/kao1-oc12-reid-trail-20261210`, 611 frames;
123 observed, 488 LOST, last observation 16.3s. Visual samples follow changed IDs
12/77/259/15 but do not establish exhaustive identity accuracy or complete tracking.
Initial failed run `results/kao1-oc12-reid-20261210` falsely reacquired another
rider at 22.2s; retained as evidence. Fixed motion prediction no longer resets to
the old location after long gaps. Full tracking after 16.3s remains unresolved.
Weights/source provenance: [OSNet](vendor/osnet/README.md).


### Fixed identity + local search experiment

User rejected the earlier post-5s association as another vehicle; its 16.3s
observation endpoint is NOT evidence of correct identity tracking.
Use the same command with `--config test/target_reid_fixed.json` and a new output.
This mode never updates the original OSNet identity or color reference. It adds
three vertical HSV color histograms and bounding-box aspect comparison (not
segmented silhouettes). All appearance gates must pass. Search is restricted to
two last-observed box heights, with motion prediction capped at one second;
it continues checking every later frame while LOST without moving the search
anchor or relaxing thresholds. Reappearance requires three consecutive matches.
These numerical choices are explicit experimental configuration, not calibrated
traffic rules. OC16 is not selected; raw tracker IDs do not prove identity.

Full run: `results/kao1-oc12-fixed-20261210`: 611 frames, observed 0–39,
LOST 40–610, no reacquisition. Frame 40 fails color similarity; subsequent
candidates do not meet sustained fixed-reference evidence. This conservative
result prevents the previously reported post-5s switch but does not recover the
target. Do not report it as complete tracking. Review video:
`/home/eric/kao1-oc12-fixed.mp4`. Ten association and eight tarj checks pass.

## Reference association with YOLO26 (`yolo26_cache.py`)

This adapter uses the existing local YOLO26 model with the supplied
`OC12_reproducible/runtime` cache builders. It preserves their OSNet encoder,
full-frame/road/far crops, explicit class-wise merge NMS (0.65), crop-border
filtering, and the unchanged `track_target.py` association. Parameters below
come from the supplied reference case and must not become shared defaults.
The reference track script still has its case-specific seed and 10 FPS timing.
This is a single-target reproduction, not a general multi-object tracker.

The isolated `/tmp/ssas-oc12-reproduce-venv` supplies ONNX Runtime; the adapter
appends that environment after the existing analysis packages, retaining the
analysis environment packages. Rendering and association use the isolated
environment. Versions and model hash are saved in the result environment.json.
Run the adapter with explicit --model, --device, --imgsz, --runtime-dir and
--onnx-site arguments, followed by extract_cache or extend_far_roi_cache and
the corresponding reference script arguments. Pass the generated multiscale
cache to test/track_target.py, then render using the reference render_result.py.
Because detections change with YOLO26, compare physical identity and recovery
behavior rather than expecting identical detection indices or JSON records.
