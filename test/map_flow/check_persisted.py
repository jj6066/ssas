"""Validate DB observation identity, raw coordinates, frame order and map signs."""
import csv,json,math
from pathlib import Path
p=Path('test/map_flow/current');source=list(csv.DictReader((p/'persisted-observations.csv').open()));output=list(csv.DictReader((p/'projected.csv').open()));html=(p/'index.html').read_text();D=json.loads(html.split('const D=',1)[1].split(';const canvas=',1)[0]);metadata=json.loads((p/'persisted-source.json').read_text())
assert len(source)==len(output)==sum(map(len,D['frames']))
errors=[];pairs=0;sign_errors=[];prev={};examples=[]
for a,b in zip(source,output):
 assert a['observation_id']==b['observation_id']
 assert a['frameid']==b['frame'] and a['vehicle_id']==b['vehicle_id']
 assert a['latitude']==b['latitude'] and a['longitude']==b['longitude'],'Stored geographic value changed'
 f=int(a['frameid']);id=int(a['vehicle_id']);row=next(r for r in D['frames'][f] if r[0]==id)
 assert row[8]==float(a['latitude']) and row[9]==float(a['longitude'])
 matrix=D['presentation']['matrix'];x=float(b['svg_x']);y=float(b['svg_y'])
 denominator=matrix[2][0]*x+matrix[2][1]*y+matrix[2][2]
 assert abs(row[1]-(matrix[0][0]*x+matrix[0][1]*y+matrix[0][2])/denominator)<1e-6 and abs(row[2]-(matrix[1][0]*x+matrix[1][1]*y+matrix[1][2])/denominator)<1e-6
 if id in prev:
  af,alat,alon,ax,ay=prev[id]
  assert f>af
  if f==af+1:
   pairs+=1;dlat=float(a['latitude'])-alat;dlon=float(a['longitude'])-alon;dx=float(b['svg_x'])-ax;dy=float(b['svg_y'])-ay
   if (dlat and dlat*dy>0) or (dlon and dlon*dx<0):sign_errors.append(dict(id=id,from_frame=af,to_frame=f,dlat=dlat,dlon=dlon,dx=dx,dy=dy))
   if id in (1,2) and not any(e['id']==id for e in examples):examples.append(dict(id=id,from_frame=af,to_frame=f,previous_latitude=alat,latitude=float(a['latitude']),previous_longitude=alon,longitude=float(a['longitude']),previous_svg=[ax,ay],svg=[float(b['svg_x']),float(b['svg_y'])],dlat=dlat,dlon=dlon,dx=dx,dy=dy))
 prev[id]=(f,float(a['latitude']),float(a['longitude']),float(b['svg_x']),float(b['svg_y']))
result=dict(source_run=metadata['run_id'],source_video_sha256=metadata['checksum_sha256'],persisted_observations=len(source),vehicle_ids=metadata['distinct_vehicle_ids'],raw_values_exactly_preserved=True,consecutive_pairs_checked=pairs,latitude_or_longitude_sign_inversions=len(sign_errors),sign_errors=sign_errors[:20],examples=examples,image_recalibration=False,vehicle_rigid_registration=False,background_rigid_registration=True,road_snapping=False,limits='Checks displayed points against DB coordinates. It does not prove DB calibration agrees with the physical scene.')
(p/'persisted-check.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));assert not sign_errors
