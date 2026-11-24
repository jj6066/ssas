"""Compare worker OCR with its retained legacy fallback on explicit fixtures."""
import argparse
import json
from pathlib import Path
import shutil
import sys

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root), str(root/'backend')]
from workers.video_intake_worker import read_clock, read_clock_legacy, UnreliableClock

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--images', type=Path, required=True)
p.add_argument('--output', type=Path, required=True)
p.add_argument('--timezone', required=True)
a = p.parse_args()
rows = []
for path in sorted(a.images.glob('*.png')):
    row = {'image':str(path)}
    for name, function in [('current', read_clock), ('legacy', read_clock_legacy)]:
        try:
            row[name] = function(path, a.timezone, shutil.which('tesseract')).isoformat()
        except UnreliableClock:
            row[name] = None
    rows.append(row)
    print(json.dumps(row), flush=True)
a.output.write_text(json.dumps(rows, indent=2)+'\n')
