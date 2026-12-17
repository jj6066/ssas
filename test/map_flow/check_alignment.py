"""Check camera near/far orientation and exact observation correspondence."""
import argparse,csv,json,sys
from pathlib import Path
import cv2,numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'aerialdata'))
from geocord import RoadTransformation
p=argparse.ArgumentParser();p.add_argument('config');a=p.parse_args();c=json.loads(Path(a.config).read_text());out=Path(c['output']);report=json.loads((out/'alignment.json').read_text());d=report['display'];scale=d['scale'];corners=np.array(report['image_corner_display'])
assert max(corners[:2,1])<min(corners[2:,1]),'far corners must be above near corners'
assert abs((corners[0,1]-d['road_top'])/scale*d['meters_per_aerial_pixel']-d['extension_each_end_m'])<1e-8
assert abs((d['road_bottom']-corners[3,1])/scale*d['meters_per_aerial_pixel']-d['extension_each_end_m'])<1e-8
assert abs(corners[:,1].mean()-(d['road_top']+d['road_bottom'])/2)<1e-8
assert corners[0,0]<corners[1,0] and corners[3,0]<corners[2,0],'left/right reflection'
tr=RoadTransformation.from_control_points([(c['image'][k]['x'],c['image'][k]['y']) for k in ('lt','rt','rb','lb')],[(c['geo'][k]['latitude'],c['geo'][k]['longitude']) for k in ('lte','rte','rbe','lbe')])
source={}
for row in csv.DictReader((Path(c['tracking'])/'trajectories.csv').open()):
 if row['vehicle_id']:source[(int(row['frame']),int(row['vehicle_id']))]=row
errors=[];side_mismatches=0;near_far_mismatches=0
for row in csv.DictReader((out/'projected.csv').open()):
 raw=source[(int(row['frame']),int(row['vehicle_id']))];u,v=float(raw['bottom_center_x_px']),float(raw['bottom_center_y_px']);x,y=tr.image_to_aerial(u,v)
 dx=(float(row['svg_x'])-d['offset_x'])/scale;dy=(float(row['svg_y'])-d['offset_y'])/scale
 ru,rv=tr.aerial_to_image(dx,dy);errors.append(float(np.hypot(ru-u,rv-v)))
 side_mismatches+=int(np.sign(x-np.polyval(report['divider_middle_aerial'],y))!=np.sign(dx-np.polyval(report['divider_middle_aerial'],dy)))
 near_far_mismatches+=int((y<tr.aerial_height/2)!=(dy<tr.aerial_height/2))
assert max(errors)<1e-6 and side_mismatches==0 and near_far_mismatches==0
# Additional frames halfway between the temporal-median inputs: yellow pixels
# should remain around the same divider; vehicles/occlusion can affect this check.
times=report['source_times_seconds'];indices=[0,len(times)//2,len(times)-2];cap=cv2.VideoCapture(c['video']);heldout=[]
for i in indices:
 t=(times[i]+times[i+1])/2;cap.set(cv2.CAP_PROP_POS_MSEC,t*1000);ok,im=cap.read();assert ok
 aerial=cv2.warpPerspective(im,np.array(tr.aerial_homography),(tr.aerial_width,tr.aerial_height));mask=cv2.inRange(cv2.cvtColor(aerial,cv2.COLOR_BGR2HSV),np.array(c['alignment']['yellow_hsv_low']),np.array(c['alignment']['yellow_hsv_high']));y,x=np.where(mask>0)
 residual=np.abs(x-np.polyval(report['divider_middle_aerial'],y));heldout.append(dict(time_seconds=t,yellow_pixels=len(x),median_distance_to_fitted_divider_px=float(np.median(residual)),p90_distance_px=float(np.percentile(residual,90))))
cap.release();result=dict(observations=len(errors),roundtrip_max_image_px=max(errors),left_right_side_mismatches=side_mismatches,near_far_mismatches=near_far_mismatches,far_up=True,extension_each_end_m=d['extension_each_end_m'],observation_centered=True,heldout_marking_checks=heldout,limits='Image-plane correspondence only; yellow-pixel checks include possible cars and do not establish absolute geographic accuracy')
(out/'alignment-check.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
