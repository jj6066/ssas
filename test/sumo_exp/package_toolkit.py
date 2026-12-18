"""Build a code-only release. Never include local results, inputs or test files."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from toolkit.engine import VERSION

root = Path(__file__).resolve().parent
dest = root / "release"
dest.mkdir(exist_ok=True)
name = "SUMO_Experiment_Toolkit"
archive = dest / (name + ".zip")
files = """check_environment.py replay_observed.py run_baseline.py
compare_observed.py calibrate_model.py traffic_volume.py speed_limit.py
vehicle_mix.py car_following.py lane_changing.py batch_run.py compare_scenarios.py
menu.py menu.bat menu.sh engine.py cli.py replay.py README.md""".split()
with ZipFile(archive, "w") as z:
    for filename in sorted(files):
        entry = ZipInfo(name + "/" + filename)
        entry.external_attr = (0o100755 if filename.endswith(".sh") else 0o100644) << 16
        z.writestr(
            entry,
            (root / "toolkit" / filename).read_bytes(),
            compress_type=ZIP_DEFLATED,
        )
with ZipFile(archive) as z:
    assert z.testzip() is None and len(z.namelist()) == len(files)
meta = dict(
    version=VERSION,
    filename=archive.name,
    size_bytes=archive.stat().st_size,
    sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
)
(dest / "toolkit.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf8")
print(meta)
