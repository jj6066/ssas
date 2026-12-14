"""Render an existing result read-only; does not rerun detection or tracking."""
import argparse
import json
from pathlib import Path
import sqlite3
import time
import numpy as np
from road_tracking.common import digest,dump
from road_tracking.render import render


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();out=a.output.resolve()
    if not out.is_relative_to(Path(__file__).resolve().parent) or out.exists():
        p.error('Use a new output directory under test/')
    m=json.loads((a.run/'manifest.json').read_text())
    if m['status']!='succeeded':p.error('Tracking must have completed')
    dbpath=(a.run/'tracking.sqlite3').resolve();before=digest(dbpath)
    out.mkdir(parents=True);began=time.monotonic()
    report=dict(status='running',source=str(a.run.resolve()),tracking_sha256=before,
                frames=m['processed_frames'],fps=m['fps'],label_style='red background, white text, white border')
    try:
        with sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True) as db:
            render(Path(m['video']),out,db,m['processed_frames'],m['fps'],m['width'],m['height'],np.array(m['polygon'],np.int32),passes=a.run/'passes.json')
        assert digest(dbpath)==before
        report.update(status='succeeded',elapsed_seconds=time.monotonic()-began,
                      renderer_sha256=digest(Path(__file__).with_name('road_tracking')/'render.py'))
    except BaseException as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        dump(out/'render-manifest.json',report)
    print(out/'preview.mp4',flush=True)


if __name__=='__main__':main()
