"""Replay immutable saved detector observations with an experimental tracker.

Only the new output copy is written. No inference, GPU, application DB or SSAS
service is used. Observation IDs, raw boxes, features, and frame coverage persist.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import sqlite3
import time
import tempfile
import numpy as np
from road_tracking.common import digest,dump
from road_tracking.engine import load_frames,export,validate_config
from road_tracking.core import forward_track,recover_local
from road_tracking.render import render
from road_tracking.passes import refine


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--config',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--no-video',action='store_true')
    p.add_argument('--replace-replay',action='store_true',help='Refresh an existing replay from the same source')
    a=p.parse_args()
    out=a.output.resolve()
    root=Path(__file__).resolve().parent
    if not out.is_relative_to(root) or out==root or out==a.source.resolve():
        p.error('Use a separate output directory under test/')
    if out.exists():
        if not a.replace_replay or not (out/'manifest.json').is_file():
            p.error('Existing replay requires --replace-replay')
        old=json.loads((out/'manifest.json').read_text())
        if old.get('source')!=str(a.source.resolve()) or old.get('inference_performed') is not False:
            p.error('Only a replay of the same source may be replaced')
    prior=json.loads((a.source/'manifest.json').read_text())
    if prior['status']!='succeeded':
        p.error('Source must have a successful manifest')
    config=json.loads(a.config.read_text());validate_config(config)
    source_db=(a.source/'tracking.sqlite3').resolve()
    source_hash=digest(source_db)
    count,fps=prior['processed_frames'],prior['fps']
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as stage:
        run(a, Path(stage), prior, config, source_db, source_hash, count, fps)
        for path in sorted(Path(stage).iterdir(), key=lambda path:path.name=='manifest.json'):
            target=out/path.name
            if path.is_dir():
                target.mkdir(exist_ok=True)
                for item in path.iterdir():
                    item.replace(target/item.name)
            else:
                path.replace(target)
    print(out,flush=True)


def run(a, out, prior, config, source_db, source_hash, count, fps):
    db=sqlite3.connect(out/'tracking.sqlite3')
    report=dict(prior,status='running',config=config,experiment='iterative_crossing_review',
                source=str(a.source.resolve()),source_tracking_sha256=source_hash,
                inference_performed=False,execution='CPU replay of saved detections/features',
                code_sha256={p.name:digest(p) for p in Path(__file__).with_name('road_tracking').glob('*.py')})
    for key in ['elapsed_seconds','detection_seconds','forward_seconds','recovery_seconds']:
        report.pop(key,None)
    began=time.monotonic()
    try:
        with sqlite3.connect(source_db.as_uri()+'?mode=ro',uri=True) as source:
            source.backup(db)
        original={r[0]:r[1] for r in db.execute('SELECT id,vehicle_id FROM observation')}
        db.execute('DROP INDEX IF EXISTS exclusive_frame_identity')
        db.execute('UPDATE observation SET fragment_id=NULL,vehicle_id=NULL')
        db.commit()
        frames=load_frames(db,count,fps)
        audit=[];started=time.monotonic()
        nodes,events,assignments,pending=forward_track(frames,config['tracking'],audit)
        report['forward_seconds']=time.monotonic()-started
        started=time.monotonic()
        identity,links,recovery=recover_local(nodes,frames,pending,config['tracking'])
        refine(frames,prior['polygon'],db,config,out,report,nodes,assignments,identity,links,events)
        report['recovery_seconds']=time.monotonic()-started
        gaps=export(db,out,fps,nodes,identity,links,events)
        dump(out/'events.json',events);dump(out/'recovery.json',recovery);dump(out/'association-audit.json',audit)
        mapping=defaultdict(Counter)
        for obs_id,fragment in assignments.items():
            mapping[original[obs_id]][identity[fragment]]+=1
        dump(out/'baseline-to-new.json',{str(k):dict(v) for k,v in mapping.items()})
        # Exact detector/feature lineage and exclusivity; not identity accuracy.
        with sqlite3.connect(source_db.as_uri()+'?mode=ro',uri=True) as source:
            for query in ['SELECT * FROM detection ORDER BY frame,det_index',
                          'SELECT id,frame,det_index,class_group,feature FROM observation ORDER BY id',
                          'SELECT * FROM processed_frame ORDER BY frame']:
                assert list(source.execute(query))==list(db.execute(query)),query
        assert db.execute('SELECT count(*) FROM processed_frame').fetchone()[0]==count
        assert all(len({identity[assignments[o.index]] for o in rows if o.index in assignments})==
                   sum(o.index in assignments for o in rows) for rows in frames)
        report.update(fragments=len(nodes),identities=len(set(identity.values())),recovery_links=len(links),
                      recovery_sources=len(pending),recovery_status=dict(Counter(r['status'] for r in recovery)),
                      observations=sum(map(len,frames)),assigned_observations=len(assignments),
                      unassigned_observations=sum(map(len,frames))-len(assignments),gaps=len(gaps),
                      event_reasons=dict(Counter(e['reason'] for e in events)),
                      detector_and_feature_lineage='exact_match',frame_identity_exclusivity='passed')
        print(json.dumps({k:report[k] for k in ['fragments','identities','assigned_observations','recovery_links','event_reasons']}),flush=True)
        if not a.no_video:
            video_dir=out/'video'
            video_dir.mkdir()
            render(Path(prior['video']),video_dir,db,count,fps,prior['width'],prior['height'],np.array(prior['polygon'],np.int32),
                   passes=out/'passes.json')
            dump(video_dir/'render-manifest.json',dict(status='succeeded',tracking_sha256=digest(out/'tracking.sqlite3'),
                 frames=count,fps=fps,renderer_sha256=digest(Path(__file__).with_name('road_tracking')/'render.py')))
        report['preview']=None if a.no_video else 'video/preview.mp4'
        assert digest(source_db)==source_hash,'Original database changed'
        report.update(status='succeeded',elapsed_seconds=time.monotonic()-began)
    except BaseException as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        db.close();dump(out/'manifest.json',report)


if __name__=='__main__':
    main()
