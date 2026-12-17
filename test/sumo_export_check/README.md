# SUMO export validation

2026-12-16 tested the existing 2026-11-03 songshan13 export at
`/home/eric/data/trans/site-6cbf3fd6/projects/songshan13-564d4060/sumo`.
The manifest binds it to project 564d4060-20b5-4b2b-bcc0-031b2b0303ef and
run 16896604-5dc0-4bfb-ad0c-8ae0f1713dcf. The current database no longer has
this project. The active neighboring export belongs to songshan14 and was not
substituted. No video analysis, production writes, or service changes occurred.

Run from /var/www/ssas with explicit paths:

```sh
/usr/bin/python3 test/sumo_export_check/check.py \
  --source /home/eric/data/trans/site-6cbf3fd6/projects/songshan13-564d4060/sumo \
  --output /var/www/ssas/test/sumo_export_check/current \
  --xsd-dir /usr/share/sumo/data/xsd
```

The earth Python lacked lxml. The installed system Python provides lxml 5.2.1.
No package installation was needed. Source files remain unchanged. Simulations
run against copies under current and save logs, summaries and tripinfo there.

## Results

- SUMO 1.27.1 successfully completed both routes and flows configurations.
- Each loaded, inserted and arrived 457 vehicles, with zero waiting/running at
  completion, collisions, teleports and discarded vehicles. No stderr messages.
- net.xml, both route files, and both FCD files pass installed XSD validation.
- Both sumocfg files fail current sumoConfiguration.xsd validation because
  their root is configuration while the schema declares sumoConfiguration.
  The native simulator accepts the legacy root. The test preserves this failure
  and reports passed=false. No root tag or schema was altered to force a pass.
- All 32 manifest file checksum entries match.
- FCD contains 47968 observations, 457 IDs and 12013 strictly ordered timesteps.
  Times range from 47.73688439220354 to 3584.8 seconds.
- All observations match the saved source identity/time, with maximum front
  bumper coordinate conversion difference 1.42e-14 m.
- 2742 observations omit speed, consistent with the source export manifest.

## Limits

This verifies a historical export's format and executability, not a current
SSAS download endpoint, independent tracking accuracy, or surveyed road geometry.
The export declares estimated geometry and single-edge first-observed demand.
Simulation movement differs from measured FCD playback. The network manifest
records a maximum nearest direction-lane distance of 12.1896 m, so spatial
agreement is not established by successful loading. No production fix was made.
