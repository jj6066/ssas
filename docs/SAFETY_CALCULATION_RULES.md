# Safety calculation rules

Read before changing traffic/safety calculation, geometry, or result publication.
These existing approved rules do not authorize new calculations or data mutations.

## Safety-conflict and TTC scope

- Treat conflict-point geometry and TTC as separate validation stages.
- For TTC work, limit changes to calculation code, verification, migrations,
  and PostgreSQL writes. The global backend-only restriction above applies.
- Calculate longitudinal TTC from physical bumper clearance:
  `leader_front_position_m - leader_length_m - ego_front_position_m`, divided
  by positive closing speed. Do not subtract SUMO `minGap`.
- Decision recorded 2026-09-12: calculated traffic and safety results are
  current-state data, not an accumulating version history. Each Processing Run
  keeps at most one TTC, conflict, PET, PPET, SGAP, TGAP, DRAC, MDRAC, BR, and
  traffic result. A recalculation transactionally replaces the current rows,
  writes the new result directly to PostgreSQL, and rolls back to the previous
  working result if publication fails. Compatibility `version` columns remain
  fixed at 1; do not reintroduce `max(version)+1`, supersession chains, or copy
  conflict events solely to publish another calculation version.
- Decision recorded 2026-09-12: calibrated tracking `bottom_center` is the raw
  detection anchor and must be retained for lineage and QA. Safety geometry uses
  persisted canonical `center_x_m/center_y_m/safety_heading_rad`, derived from
  that anchor using reliable motion, physically bounded yaw, and half vehicle
  length. Stopped-position jitter must never rotate an OBB, and future path
  interpolation must not introduce an instantaneous heading change. TTC OBB and
  Conflict Point must both read the same vehicle-pose fields. Preserve the raw
  continuous TTC solver value, but interval-censor any value below the video's
  physical observation interval instead of presenting millisecond false
  precision. Group one vehicle-pair interaction across temporary TTC-negative
  gaps while both vehicles remain continuously observed and physically engaged;
  split only on disengagement, lost continuity, or a distinct conflict region.
  TTC predicted position and observed Conflict Point are
  separate database fields; geometry publication must never overwrite or clear
  the TTC prediction. Keep the declared 1.0 m observed-path rule unless the user
  explicitly changes it, and record the full distance distribution rather than
  tuning a threshold to obtain a desired count. Do not map PET validity directly
  to Conflict Points. Do not modify the frontend for Conflict Point work.

