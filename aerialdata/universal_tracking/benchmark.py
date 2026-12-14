"""Run all five ablations through independent stage processes and evaluate."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from .common import dump,output_directory,load_config


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['cache','config','output','trackeval-dir']:p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--geometry',type=Path)
    p.add_argument('--ground-truth',type=Path)
    p.add_argument('--iou-threshold',type=float)
    a=p.parse_args();load_config(a.config)
    if a.ground_truth is not None and a.iou_threshold is None:p.error('Ground truth requires an explicit evaluation IoU')
    out=output_directory(a.output);completed=[]
    report=dict(status='running',completed_modes=completed,independent_processes=True)
    try:
        for mode in ['ocsort','reid','hierarchical','mht','global']:
            tracklets=out/(mode+'-tracklets');identities=out/(mode+'-identities')
            command=[sys.executable,'-B','-m','aerialdata.universal_tracking.tracklets','--cache',str(a.cache),
                     '--config',str(a.config),'--mode',mode,'--output',str(tracklets)]
            if a.geometry:command.extend(['--geometry',str(a.geometry)])
            with (out/(mode+'.log')).open('w') as log:
                subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
                subprocess.run([sys.executable,'-B','-m','aerialdata.universal_tracking.associate',
                    '--tracklets',str(tracklets),'--output',str(identities)],stdout=log,stderr=subprocess.STDOUT,check=True)
            completed.append(mode);print(f'Completed {mode}',flush=True)
        command=[sys.executable,'-B','-m','aerialdata.universal_tracking.evaluate','--runs',
            *[str(out/(mode+'-identities')) for mode in completed],'--trackeval-dir',str(a.trackeval_dir),
            '--output',str(out/'evaluation')]
        if a.iou_threshold is not None:command.extend(['--iou-threshold',str(a.iou_threshold)])
        if a.ground_truth:command.extend(['--ground-truth',str(a.ground_truth)])
        subprocess.run(command,check=True)
        report.update(status='succeeded',validation='missing_ground_truth' if a.ground_truth is None else 'metrics_available_not_automatic_acceptance',
            physical_constraints='missing' if a.geometry is None else 'provided')
    except BaseException as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}');raise
    finally:dump(out/'benchmark.json',report)


if __name__=='__main__':main()
