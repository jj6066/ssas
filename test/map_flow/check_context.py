"""Check surrounding coverage and mapped observations against drawn road geometry."""
import argparse,csv,json,sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent/'.deps'))
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'aerialdata'))
from geocord import RoadTransformation
from pyproj import CRS,Transformer
from shapely import wkt
from shapely.geometry import Point
p=argparse.ArgumentParser();p.add_argument('config');a=p.parse_args();c=json.loads(Path(a.config).read_text());out=Path(c['output']);r=json.loads((out/'alignment.json').read_text());d=r['display'];R=np.array(r['fit']['rotation']);t=np.array(r['fit']['translation_m']);surface=wkt.loads(r['road_surface_wkt']);divider=wkt.loads(r['rendered_divider_wkt'])
assert np.allclose(R.T@R,np.eye(2),atol=1e-12) and abs(np.linalg.det(R)-1)<1e-12,'scaling or reflection'
assert min(r['actual_margins_west_east_south_north_m'])>=50-1e-8
assert '世賢路四段' in r['road_names'] and '民生南路' in r['road_names']
tr=RoadTransformation.from_control_points([(c['image'][k]['x'],c['image'][k]['y']) for k in ('lt','rt','rb','lb')],[(c['geo'][k]['latitude'],c['geo'][k]['longitude']) for k in ('lte','rte','rbe','lbe')])
crs=CRS.from_proj4(f"+proj=aeqd +lat_0={r['origin_lat']} +lon_0={r['origin_lon']} +datum=WGS84 +units=m");project=Transformer.from_crs(4326,crs,always_xy=True)
def ground(u,v):
 la,lo=tr.image_to_geographic(u,v);return np.array(project.transform(lo,la))
def registered_divider(y):
 x=np.polyval(r['fit']['divider_aerial'],y);return R@ground(*tr.aerial_to_image(x,y))+t
far=registered_divider(0);near=registered_divider(tr.aerial_height-1);direction=(far-near)/np.linalg.norm(far-near);right=np.array([direction[1],-direction[0]])
raw={}
for row in csv.DictReader((Path(c['tracking'])/'trajectories.csv').open()):
 if row['vehicle_id']:raw[(int(row['frame']),int(row['vehicle_id']))]=row
outside=[];side_errors=[];distance_errors=[];projection_errors=[];previous={};ambiguous=0
for row in csv.DictReader((out/'projected.csv').open()):
 key=(int(row['frame']),int(row['vehicle_id']));src=raw[key];u,v=float(src['bottom_center_x_px']),float(src['bottom_center_y_px']);q=ground(u,v);mapped=R@q+t
 actual=np.array([d['x0']+(float(row['svg_x'])-30)/d['scale'],d['y1']-(float(row['svg_y'])-110)/d['scale']]);projection_errors.append(float(np.linalg.norm(actual-mapped)))
 if not surface.buffer(.01).covers(Point(mapped)):outside.append(dict(frame=key[0],id=key[1],distance_m=surface.distance(Point(mapped))))
 ax,ay=tr.image_to_aerial(u,v);image_side=ax-np.polyval(r['fit']['divider_aerial'],ay);foot=np.array(divider.interpolate(divider.project(Point(mapped))).coords[0]);map_side=float(np.dot(mapped-foot,right))
 if abs(map_side)<.01:ambiguous+=1
 elif np.sign(image_side)!=np.sign(map_side):side_errors.append(dict(frame=key[0],id=key[1],image_side=image_side,map_side_m=map_side))
 if key[1] in previous:
  prev,prevmap=previous[key[1]];distance_errors.append(float(abs(np.linalg.norm(q-prev)-np.linalg.norm(mapped-prevmap))))
 previous[key[1]]=(q,mapped)
result=dict(observations=len(projection_errors),outside_drawn_road=len(outside),outside_examples=outside[:10],wrong_side_of_drawn_divider=len(side_errors),side_examples=side_errors[:10],within_1cm_divider_ambiguous=ambiguous,max_pair_distance_change_m=max(distance_errors),max_projection_error_m=max(projection_errors),margins_m=r['actual_margins_west_east_south_north_m'],roads=r['road_names'],rigid_transform_no_reflection=True,limits='Drawing agreement and relative-side checks; absolute position along road still inherits original calibration, not independent surveyed validation')
(out/'context-check.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False));assert max(distance_errors)<1e-8 and max(projection_errors)<1e-8
assert not side_errors,'Observed left/right side does not match drawn divider'
assert not outside,'Observations remain outside drawn road'
