"""CLI adapter for the independent engine; no production application imports."""
import argparse
import json
from pathlib import Path
from road_tracking import track_video


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--video',type=Path,required=True)
    p.add_argument('--roi',type=Path,required=True,help='JSON containing lt,rt,lb,rb pixel pairs')
    p.add_argument('--config',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--mode',choices=['low'],required=True)
    p.add_argument('--max-seconds',type=float,required=True)
    a=p.parse_args()
    # This task's CLI confines new output to test; the reusable engine has no site paths.
    root=Path(__file__).resolve().parent
    if not a.output.resolve().is_relative_to(root) or a.output.resolve()==root:
        p.error('This experimental CLI only writes to a new directory under test/')
    roi=json.loads(a.roi.read_text())
    config=json.loads(a.config.read_text())
    result=track_video(a.video,roi['lt'],roi['rt'],roi['lb'],roi['rb'],mode=a.mode,
                       config=config,output_dir=a.output,max_seconds=a.max_seconds)
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
