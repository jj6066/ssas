"""Compare the actual displayed black SVG path to both blue rectangle sides."""
import json,re,xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from shapely.geometry import LineString,Point
from shapely.ops import unary_union
p=Path('test/map_flow/current');root=ET.fromstring((p/'base.svg').read_text());black=next(e for e in root.iter() if e.get('id')=='calibrated-road-boundary');blue=next(e for e in root.iter() if e.tag.endswith('polygon'))
segments=[]
for part in black.get('d').split('M ')[1:]:
 pairs=[[float(n) for n in pair.split(',')] for pair in part.strip().split(' L ')];segments.append(LineString(pairs))
boundary=unary_union(segments);roi=np.array([[float(n) for n in pair.split(',')] for pair in blue.get('points').split()]);errors=[]
for a,b in [(roi[0],roi[3]),(roi[1],roi[2])]:
 for t in np.linspace(0,1,101):errors.append(boundary.distance(Point(a+(b-a)*t)))
result=dict(black_path_id=black.get('id'),sampled_edge_points=len(errors),maximum_blue_black_separation_svg_px=max(errors),rectangle_top_delta_y=float(roi[0,1]-roi[1,1]),rectangle_bottom_delta_y=float(roi[2,1]-roi[3,1]),rectangle_left_delta_x=float(roi[0,0]-roi[3,0]),rectangle_right_delta_x=float(roi[1,0]-roi[2,0]))
(p/'shared-boundary-check.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));assert max(errors)<1e-6;assert all(abs(v)<1e-6 for k,v in result.items() if k.startswith('rectangle_'))
