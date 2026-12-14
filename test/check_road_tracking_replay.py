"""Real-cache continuity regression and evidence integrity; IDs are CLI inputs."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
from road_tracking.common import dump,digest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--candidate',type=Path,required=True)
    p.add_argument('--continuous-ids',type=int,nargs='+',required=True)
    p.add_argument('--separate-id',type=int,required=True)
    p.add_argument('--report-name',default='continuity-regression.json')
    a=p.parse_args()
    if Path(a.report_name).name!=a.report_name:p.error('Report name must be a filename')
    baseline=sqlite3.connect((a.baseline/'tracking.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
    candidate=sqlite3.connect((a.candidate/'tracking.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
    report=dict(status='running',required_baseline_ids=a.continuous_ids,checks={})
    try:
        old={r[0]:r for r in baseline.execute('SELECT id,frame,vehicle_id FROM observation')}
        new={r[0]:r for r in candidate.execute('SELECT id,frame,vehicle_id FROM observation')}
        assert old.keys()==new.keys()
        ids=set();details=[]
        for prior_id in a.continuous_ids:
            rows=[r for r in old.values() if r[2]==prior_id]
            assert rows,f'No original ID {prior_id}'
            destinations=Counter(new[r[0]][2] for r in rows)
            assert None not in destinations,f'Lost observations for old ID {prior_id}'
            ids.update(destinations)
            details.append(dict(baseline_id=prior_id,observations=len(rows),candidate_ids=dict(destinations)))
        assert len(ids)==1,f'Identity still splits: {ids}'
        report['checks']['reported_continuity']=details
        independent=[r for r in old.values() if r[2]==a.separate_id]
        assert independent
        assert all(new[r[0]][2] not in ids for r in independent),'Distinct baseline trajectory falsely merged'
        report['checks']['separate_baseline_identity']='preserved'
        assert not candidate.execute('''SELECT frame,vehicle_id,COUNT(*) FROM observation WHERE vehicle_id IS NOT NULL
            GROUP BY frame,vehicle_id HAVING COUNT(*)>1''').fetchall()
        report['checks']['frame_identity_exclusivity']='passed'
        for query in ['SELECT * FROM detection ORDER BY frame,det_index',
                      'SELECT id,frame,det_index,class_group,feature FROM observation ORDER BY id',
                      'SELECT * FROM processed_frame ORDER BY frame']:
            assert list(baseline.execute(query))==list(candidate.execute(query))
        report['checks']['unchanged_detection_feature_frame_inputs']='passed'
        manifest=json.loads((a.candidate/'manifest.json').read_text())
        # Comparison baseline may be a previous replay, while provenance points
        # to the immutable original detector cache. Verify the actual source.
        assert digest(Path(manifest['source'])/'tracking.sqlite3')==manifest['source_tracking_sha256']
        report['checks']['original_database_hash']='unchanged'
        report.update(status='passed',scope='reported IDs plus structural checks, not whole-video identity accuracy')
    except BaseException as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        baseline.close();candidate.close()
        dump(a.candidate/a.report_name,report)
        print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
