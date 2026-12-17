import json,math
from pathlib import Path
p=Path('test/map_flow/current');html=(p/'index.html').read_text();d=json.loads(html.split('const D=',1)[1].split(';const canvas=',1)[0]);tracks={}
for f,rows in enumerate(d['frames']):
 for row in rows:
  tracks.setdefault(row[0],[]).append((f,row))
  heading,trail=row[6:]
  if heading is not None:assert math.isfinite(heading)
  if len(trail)>1:assert trail[-1]==row[1:3]
results=[]
# These two vehicles were identified from the original first/last frames.
for vid,expected in [(107,'southwest_away_from_camera'),(100,'northeast_toward_camera')]:
 rows=tracks[vid];(fa,a),(fb,b)=rows[0],rows[-1];dx,dy=b[1]-a[1],b[2]-a[2]
 assert (dx<0 and dy>0) if vid==107 else (dx>0 and dy<0)
 results.append(dict(vehicle_id=vid,first_frame=fa,last_frame=fb,svg_dx=dx,svg_dy=dy,direction=expected,first_image_bottom_center=a[4:6],last_image_bottom_center=b[4:6]))
r=dict(camera_direction='southwest, supplied by user',north_up=True,examples=results,meaning='Actual serialized playback points checked, not only projection formula; identity quality remains experimental')
(p/'direction-check.json').write_text(json.dumps(r,indent=2));print(json.dumps(r))
