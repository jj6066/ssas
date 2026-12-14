"""Replay the supplied single-target method from an explicit multi-target ID seed."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import numpy as np
from track_target import run, write_csv


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--result',type=Path,required=True)
    p.add_argument('--track-id',type=int,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    out=a.output.resolve()
    if out.exists() or out.is_relative_to(Path('/var/www')):
        p.error('Output must be a new directory outside /var/www')
    source=json.loads((a.result/'summary.json').read_text())
    source_rows=json.loads((a.result/'tracks.json').read_text())
    seeds=[r for r in source_rows if r['track_id']==a.track_id and r['detection_index'] is not None]
    if not seeds: p.error('No observed seed for requested ID')
    seed=min(seeds,key=lambda r:r['frame'])
    with np.load(a.result/'all_detections_osnet.npz') as archive:
        data={key:archive[key] for key in archive.files}
    if int(data['detections'][seed['detection_index'],5])!=0:
        p.error('The supplied single-target method requires a person seed')
    original=Path(__file__).with_name('track_target.py')
    old_hash=hashlib.sha256(original.read_bytes()).hexdigest()
    rows=run(data,'appearance',seed_frame=seed['frame'],seed_box=seed['bbox'])
    assert rows[seed['frame']]['detection_index']==seed['detection_index']
    fps=float(data['fps'])
    for row in rows: row['time_s']=round(row['frame']/fps,6)
    out.mkdir(parents=True)
    (out/'appearance.json').write_text(json.dumps(rows,indent=2)+'\n')
    write_csv(out/'appearance.csv',rows)
    label=f'P{a.track_id}'
    observed=[r for r in rows if r['detection_index'] is not None]
    summary=dict(status='running',source_result=str(a.result.resolve()),source_track_id=a.track_id,
        video=source['inputs']['video'],seed=seed,frames=len(rows),fps=fps,
        original_program_sha256=old_hash,observed_frames=len(observed),
        last_observed_frame=observed[-1]['frame'],last_observed_seconds=observed[-1]['time_s'],
        states=dict(Counter(r['state'] for r in rows)),
        reacquired=[dict(frame=r['frame'],gap_frames=r['gap_frames']) for r in rows if r['state']=='REACQUIRED'],
        method='Original single-target appearance run; other track IDs are not used after initialization',
        limitations=['Same-class detections remain candidates; no competing tracks or automatic new identities',
                    'One person target, not complete vehicle geometry; no plate OCR',
                    'Accepted endpoint is not identity accuracy; review required'])
    try:
        subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('render_target.py')),
            '--video',summary['video'],'--tracks',str(out/'appearance.json'),
            '--out',str(out/'tracking.mp4'),'--title',label+'｜YOLO26＋OSNet 單目標追蹤（無其他軌跡競爭）',
            '--target-label',label,'--seed-frame',str(seed['frame'])],check=True)
        subprocess.run(['ffmpeg','-v','error','-i',str(out/'tracking.mp4'),'-f','null','-'],check=True)
        probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-select_streams','v:0',
            '-show_entries','stream=codec_name,pix_fmt,nb_read_frames,duration','-of','json',str(out/'tracking.mp4')],text=True))
        assert int(probe['streams'][0]['nb_read_frames'])==len(rows)
        assert hashlib.sha256(original.read_bytes()).hexdigest()==old_hash
        summary.update(status='succeeded',video_validation=probe)
    except BaseException as exc:
        summary.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        (out/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(summary,indent=2,ensure_ascii=False))


if __name__=='__main__':main()
