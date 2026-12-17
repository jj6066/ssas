# User-provided SUMO ZIP verification

Tested /home/eric/Downloads/sumo-export (9).zip without modifying it.
SHA256 b40fa48f5255ca7e484433b672a84f1136b332878e83c99b19abe8dd58eb7835.
Manifest Run e6a4ae81-a6ab-4159-ae37-fe7eca8930d7 belongs to current project
songshan14-423a49d0 per the read-only database lookup in this session.
This is separate from the prior historical songshan13 check.

Reproduce from /var/www/ssas:

```sh
/usr/bin/python3 test/sumo_export_check/check_zip.py \
  --zip '/home/eric/Downloads/sumo-export (9).zip' \
  --output /var/www/ssas/test/sumo_export_check/uploaded \
  --xsd-dir /usr/share/sumo/data/xsd
```

ZIP CRC and all 19 packaged file checksums pass. Six data XML files pass
installed XSD validation. Both sumocfg files retain the legacy configuration
root and fail the installed sumoConfiguration.xsd root declaration, while
SUMO 1.27.1 accepts and executes both without stderr.

Both complete at simulation time 3585, with 886 loaded, inserted and arrived,
zero running/waiting/discarded, collisions and teleports. No end time override
or ignore-route-errors option was used. Actual observed FCD continues to 3599,
which illustrates that simulated demand is not measured trajectory playback.
FCD has 65206 observations, 886 IDs, 12648 strictly ordered timestamps and 5316
missing speed attributes. Source and manifest observation counts agree.
All 886 initial assignments have compatible directions; maximum assignment
lane-center distance is 3.172824079 m. This does not validate every observed
point against physical lane boundaries or establish surveyed geometry.

The manifest also references 182 files absent from ZIP. Exporter code deliberately
excludes MP4 and nested HLS files, so these are media references, not required
simulation input failures. The archive is not a self-contained copy of all
manifest-listed display media. Full details and original errors are in report.json.
No formal source, database, service or original archive changes were made.
