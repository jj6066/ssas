"""Check actual rendered road against unchanged stored points and calibration ROI."""
import sys,json,csv
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'.deps'))
from shapely import wkt
from shapely.geometry import Point,Polygon
from pyproj import CRS,Transformer
p=Path('test/map_flow/current');a=json.loads((p/'alignment.json').read_text());d=a['display']
surface=wkt.loads(a['road_surface_wkt']);roi=Polygon(a['image_corner_map_m'])
project=Transformer.from_crs(4326,CRS.from_proj4(f"+proj=aeqd +lat_0={a['origin_lat']} +lon_0={a['origin_lon']} +datum=WGS84 +units=m"),always_xy=True)
rows=list(csv.DictReader((p/'projected.csv').open()));outside=[];max_error=0
for r in rows:
 x,y=project.transform(float(r['longitude']),float(r['latitude']));distance=surface.distance(Point(x,y))
 if distance>1e-6:outside.append(dict(id=r['vehicle_id'],frame=r['frame'],distance_m=distance))
 max_error=max(max_error,abs(float(r['svg_x'])-(30+(x-d['x0'])*d['scale'])),abs(float(r['svg_y'])-(110+(d['y1']-y)*d['scale'])))
result=dict(observations=len(rows),outside_road=len(outside),outside_examples=outside[:20],maximum_outside_m=max((r['distance_m'] for r in outside),default=0),roi_road_overlap_fraction=roi.intersection(surface).area/roi.area,maximum_raw_projection_error_px=max_error,minimum_context_margin_m=min(a['actual_margins_west_east_south_north_m']),yellow_divider_max_residual_m=a['fit']['rendered_divider_max_distance_m'])
(p/'road-overlap-check.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));assert not outside;assert max_error<1e-6;assert result['roi_road_overlap_fraction']>0.999;assert result['minimum_context_margin_m']>=50-1e-6
