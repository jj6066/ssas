"""Read-only snapshot of a matching SSAS Run; no application writes."""
import argparse,csv,hashlib,io,json,subprocess
from pathlib import Path
from uuid import UUID
p=argparse.ArgumentParser();p.add_argument('config');a=p.parse_args();cfg=json.loads(Path(a.config).read_text());run=str(UUID(cfg['persisted_source']['run_id']));out=Path(cfg['output'])
def sql(query):
 return subprocess.check_output(['sudo','-n','-u','postgres','psql','-X','-d','ssas','-At','-v','ON_ERROR_STOP=1','-c','BEGIN READ ONLY; '+query+'; COMMIT;'],text=True)
meta=json.loads(next(s for s in sql(f"SELECT json_build_object('run_id',r.id,'project_id',r.project_id,'calibration_id',r.calibration_id,'checksum_sha256',v.checksum_sha256,'fps',v.fps,'width',v.width,'height',v.height,'frame_count',v.frame_count) FROM core.processing_run r JOIN core.video_asset v ON v.project_id=r.project_id WHERE r.id='{run}'").splitlines() if s.startswith('{')))
h=hashlib.sha256()
with Path(cfg['video']).open('rb') as f:
 for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
assert h.hexdigest()==meta['checksum_sha256'],'Run video differs from user input'
frames=round(cfg['duration_seconds']*float(meta['fps']))
query=f"COPY (SELECT observation_id,frameid,flag AS vehicle_id,image_time_seconds,physical_time_seconds,classid,bottom_center_x_px,bottom_center_y_px,latitude,longitude,center_x_m,center_y_m,safety_heading_rad,source_kind FROM tracking.carlist WHERE run_id='{run}' AND frameid>=0 AND frameid<{frames} AND flag>=0 ORDER BY frameid,flag,observation_id) TO STDOUT WITH CSV HEADER"
text=sql(query);text='\n'.join(s for s in text.splitlines() if s not in ('BEGIN','COMMIT'))+'\n';rows=list(csv.DictReader(io.StringIO(text)));assert rows and all(r['latitude'] and r['longitude'] for r in rows)
assert len({(r['frameid'],r['vehicle_id']) for r in rows})==len(rows),'Duplicate vehicle per frame'
(out/'persisted-observations.csv').write_text(text);meta.update(requested_frames=frames,exported_observations=len(rows),distinct_vehicle_ids=len({r['vehicle_id'] for r in rows}),csv_sha256=hashlib.sha256(text.encode()).hexdigest(),database_access='BEGIN READ ONLY; SELECT/COPY TO STDOUT only',data_source='tracking.carlist persisted latitude/longitude, no image recalibration')
(out/'persisted-source.json').write_text(json.dumps(meta,indent=2));print(json.dumps(meta))
