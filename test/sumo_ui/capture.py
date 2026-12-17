"""Capture real isolated SUMO API responses for frontend UI validation; no production POST."""
import argparse
import json
import os
from pathlib import Path
from uuid import uuid4
from api_sumo_simulations import disposable, fixture, policy, Worker, check_sources, load_backend, local_api_as_user
p = argparse.ArgumentParser()
p.add_argument('--user', required=True)
p.add_argument('--sitename', required=True)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
a.run_id = uuid4()
with disposable() as (db, root, dsn):
    _, aid, _ = fixture(db, root, a)
    cfg = policy(os.environ['SSAS_SUMO_POLICY'])
    worker = Worker(dsn, cfg)
    worker.beat(db)
    check_sources(dsn, cfg)
    backend = load_backend()
    with local_api_as_user(a.user) as api:
        def get(path):
            r = api.request('GET', path); api.expect(r, 200); return api.json(r)
        base = f'/api/runs/{a.run_id}'
        cap = get(base + '/sumo-capabilities')
        source = next(s for s in cap['source_options'] if s['source_artifact_id'] == str(aid))
        payload = dict(source_artifact_id=str(aid), source_token=source['source_token'], mode='routes', **{k:v['default'] for k,v in cfg['parameter_policy'].items()})
        r = api.http.post(base + '/sumo-simulations', json=payload, headers={'Origin':api.base_url, 'Idempotency-Key':str(uuid4())})
        api.expect(r, 202)
        queued = api.json(r)
        worker.once()
        sid = queued['simulation_id']; item = f'/api/sumo-simulations/{sid}'
        detail = get(item)
        assert detail['status'] == 'succeeded', detail.get('error')
        data = dict(run_id=str(a.run_id), capabilities=cap, queued=queued, detail=detail, history=get(base+'/sumo-simulations'))
        for part in ('scene','comparison','artifacts','vehicles'):
            data[part] = get(item+'/'+part)
        times = data['scene']['time_basis']
        start = min(v for k,v in times.items() if k.endswith('begin_s') and v is not None)
        end = max(v for k,v in times.items() if k.endswith('end_s') and v is not None)
        samples=[]; t=start
        while t <= end:
            to=min(t+cfg['limits']['max_window_s'],end+0.000000001)
            url=item+f'/trajectories?source=both&start_s={t}&end_s={to}'
            page=get(url); samples.extend(page['samples'])
            while page['next_cursor']:
                page=get(url+'&cursor='+page['next_cursor']); samples.extend(page['samples'])
            t=to
        data['samples']=samples
        a.output.write_text(json.dumps(data, ensure_ascii=False))
        print('Captured isolated result:', len(samples), 'samples;', len(data['vehicles']['items']), 'vehicles')
