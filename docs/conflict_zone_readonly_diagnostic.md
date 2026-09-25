# Conflict-zone read-only diagnostic — 2026-09-22

## Scope

Read-only diagnosis of the current conflict-zone result for Processing Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`. No PostgreSQL rows, analysis source,
worker, service, migration, or frontend files were changed.

The inspected result is `analysis.conflict_zone_run`
`b3d47eb5-c143-4067-9631-bd1aede4b375`, produced by
`qualified-trajectory-geometry-first-conflict-zones-v1`.

## Current result snapshot

| Item | Count |
|---|---:|
| Safety-qualified vehicle paths | 415 |
| Pair observations accepted by the existing algorithm | 185 |
| Published conflict zones | 108 |
| `shared_corridor_zone` | 100 |
| `transverse_conflict_zone` | 8 |

## Diagnostic classification

Each of the 185 stored pair observations was read with its vehicle pair,
candidate position, path separation, original angle, arrival times, nearest
physical-kinematics headings, and configured road-lane polygons.

Classification rules used for this diagnostic only:

- Same configured lane is a longitudinal interaction, regardless of a local
  heading fluctuation; it cannot establish a fixed zone.
- Same direction with heading separation at most 20 degrees is a parallel or
  longitudinal interaction, not a fixed zone.
- A transverse candidate would require an exact intersection, distinct
  corridor evidence, and a 45–135 degree heading difference. No observation
  met all of those conditions.
- Low-angle (20–45 degrees), unmapped-lane, or otherwise incomplete cases are
  left unclassified. They require stable corridor evidence; they are not
  retained as zones.

| Diagnostic result | Observations | Recommendation |
|---|---:|---|
| Longitudinal interaction | 168 | Safety event only |
| Same-direction parallel pass | 1 | Safety event only |
| Unclassified / insufficient corridor evidence | 16 | Hold for review or corridor analysis |
| Proven canonical-zone candidate | 0 | None |

Thus 169 of 185 observations are evidence of dynamic safety interaction, not
evidence of a fixed conflict zone. The remaining 16 are not evidence for a
zone either: they lack the stable movement-corridor proof required to create
one.

At the current zone level, 98 of 108 zones contain only safety-event evidence.
The remaining 10 contain one or more unclassified observations. Ten zones have
at least one candidate point outside the currently configured lane polygons
(zones 66, 67, 71, 77, 99, 100, 103, 106, 107, and 108). This means
"outside configured lane geometry", not necessarily outside physical road;
the road boundary model may be incomplete.

## Finding

The current `shared_corridor_zone` output is not a set of road conflict zones.
It is overwhelmingly a coordinate-clustered representation of same-lane or
same-direction vehicle-pair interactions. The eight current transverse labels
also do not survive this diagnostic as proven transverse zones.

For this run, the defensible current conclusion is:

```text
Canonical conflict zones: none proven
Longitudinal / parallel safety interactions: 169 observations
Unclassified candidates requiring corridor evidence: 16 observations
```

## Limits and next step

This diagnostic deliberately did not infer new movement corridors, construct
polygons, write classification rows, or alter the published result. The next
read-only task, if approved, is to infer repeatable movement corridors from
the 415 qualified trajectories and the calibrated road geometry, then test
whether any finite, connected, jointly occupied corridor overlap exists.
