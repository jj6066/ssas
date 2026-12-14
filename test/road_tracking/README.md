# Road tracking experiment: continuous observations before re-identification

The tracking experiment has one source location: `test/` (2026-12-13 user direction).
Small code/config revisions overwrite these files; new version directories and
preservation of failed versions are not required. SSAS production is unchanged.
Current output is `test/road_tracking_results/current/`. The H.264 preview is
[video/preview.mp4](../road_tracking_results/current/video/preview.mp4).

## Iterative crossing checks

With `tracking.passes` enabled, the initial tracker below supplies fragments.
The original quadrilateral defines the far (lt–rt) and near (lb–rb) gates.
Both directions are allowed. Raw bottom centres map to a unit square for
matching only. This does not provide calibrated speeds or distances.
A lock requires exterior detections compatible with both endpoints and the
appropriate finite gate, enough actual observations, and motion and appearance
checks. A lock is an automatic decision. It cannot prove every identity.
Green boxes show locks and orange boxes need review, including unassigned boxes.

Each round freezes accepted observations. Other fragments can grow into adjacent
unclaimed measurements, join by forward and backward motion with clean appearance
references, and recover observed boxes inside gaps. Competing continuations need
a unique preference on both sides. Overlapping fragment ends need multiple
nested duplicates. All detections remain available for occlusion checks.
Existing observations of a frozen identity cannot move. No synthetic points are
added. A round without changes or the configured round limit ends the replay.
The final minimum is `minimum_tracklet_observations` (6), counted over the whole
linked ID. Shorter tracks are excluded from both CSV files and the preview.
SQLite retains all detector inputs and clears the corresponding assignments.

`passes.json` records decisions, exterior witnesses, changes and removals.
`association-audit.json` and `recovery.json` cover the initial tracker only.
The video and review sheets are samples for inspection. A jump warning can
reflect box truncation under occlusion even when the identity stays correct.

## What changed

- Immediate continuity uses predicted stable-landmark displacement, box overlap,
  class group and shape. Person-ReID similarity contributes to the cost, but
  cannot veto an otherwise clear continuation merely because a crop changes.
- Motion uses robust median-pairwise velocity and chooses top/centre/bottom
  by within-track fit residual. A partially occluded box can retain a stable roof
  while its bottom moves. ROI and exported raw bottom-centre remain unchanged.
- Sub-birth-confidence nested duplicate measurements are excluded from matching
  when containment and bottom location agree; source detections remain intact.
  Two confident detections and competitors owned by another track are preserved.
- Local recovery checks robust motion in both directions, gallery evidence and
  competing observations. After crossing the gap, replay uses the destination
  motion window rather than extending pre-occlusion velocity indefinitely.
- Optional one-to-one matching retains row/column/global ambiguity checks.
  An ambiguous match holds its existing identity and reserves candidates from
  new births; it does not instantly destroy the identity and renumber the car.
- Only a detection assigned to another existing track can provide foreground
  occlusion evidence. An unassigned potential self-crop cannot be its occluder.
- Strong appearance cannot authorize a large position jump. The old permissive
  appearance fallback was removed after it visibly switched between a white and
  black car. Longer visibility gaps require the separate retrospective path.
- Galleries update only from clean crops with sufficient similarity; uncertain
  crops cannot contaminate the reference. Raw samples remain observations only.
- Red-background, white-text, white-border IDs follow [AGENTS.md](../../AGENTS.md).

All experimental decision parameters are explicit in
[road_tracking_trial.json](../road_tracking_trial.json). New continuity settings
are displacement 0.5 normalized box dimensions, IoU 0.2, five-observation motion
history, maximum three-frame endpoint gap, and position/overlap/appearance cost
weights 0.6/0.3/0.1. The position term is a Gaussian distance cost, not linear.
These are experimental settings, not production rules or validated universal
thresholds. No parameters were selected to reach a desired total ID count.

## Entry points

The public Python signature remains:

```python
from road_tracking import track_video
result = track_video(videoname, lt, rt, lb, rb,
                     mode="low", config=config,
                     output_dir=output_dir, max_seconds=max_seconds)
```

For new inference, use `test/run_road_tracking.py` with explicit `--video`,
`--roi`, `--config`, `--output`, `--mode low`, and `--max-seconds`. The same
inputs/outputs and ROI bottom-centre convention are retained. High-camera mode
is not implemented. GPU inference still needs a GPU-visible execution context.

To isolate tracking correctness from detection changes, the completed trial used:

```bash
/home/eric/anaconda3/envs/earth/bin/python -s -B test/replay_road_tracking.py \
  --source test/results/minsheng-road-engine-180s-20261213 \
  --config test/road_tracking_trial.json \
  --output test/road_tracking_results/current --replace-replay
```

The replay refreshes outputs in place only for the same original source.
With `--no-video` any earlier video is stale. Check the manifest preview field.
This is CPU replay of saved observations/embeddings, not a new inference run or
a workaround for sandbox GPU isolation. Original SQLite is opened read-only;
only a separate copy's assignments are modified. Detector rows, feature blobs,
frame coverage and original database SHA256 are verified unchanged.

Render an existing result using `test/render_road_tracking_result.py --run RUN
--output NEW_OUTPUT`. It opens the result database read-only and needs no GPU.

## Verification and remaining failures

```bash
/home/eric/anaconda3/envs/earth/bin/python -s -B test/test_road_tracking_engine.py
/home/eric/anaconda3/envs/earth/bin/python -s -B test/check_road_tracking_replay.py \
  --baseline test/results/minsheng-road-engine-180s-20261213 \
  --candidate test/road_tracking_results/current \
  --continuous-ids 6 9 10 --separate-id 3
```

Run the sampled vehicle checks and regenerate the recovery contact sheet with

```bash
/home/eric/anaconda3/envs/earth/bin/python -s -B test/check_road_passes.py --run test/road_tracking_results/current --observations 1440 1645 1700 1805 --observations 1474 1611 1742 --observations 3255 3479 3515 3548 3557 3827 --observations 3426 3514 3550 3602 3869 --observations 5694 6067 6110 6290 --observations 1846 1869 1952 --observations 2734 2775 3303
```

The observation numbers above refer only to this exact cache. The sampled groups
cover the silver car and taxi, black and white vehicles, and three scooters.
The tests check membership, short-track filtering and actual boundary witnesses.
They do not measure full-video ID accuracy. Generic person OSNet, distant
motorcycles, cropped boxes and missing detections remain limitations.
