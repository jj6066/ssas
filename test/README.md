# Offline tracking experiments

This directory is isolated from the production pipeline. The replay reads saved
YOLO detection labels and the installed OC-SORT implementation. It does not run
YOLO, import the application pipeline, connect to PostgreSQL, publish results,
change tracker settings, or restart services. Outputs must be new subdirectories
of this directory; existing experiments are never overwritten.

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
