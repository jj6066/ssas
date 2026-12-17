import argparse,csv,hashlib,json,xml.etree.ElementTree as ET,sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent/'.deps'))
from pyproj import CRS,Transformer
p=argparse.ArgumentParser();p.add_argument('config');a=p.parse_args();c=json.loads(Path(a.config).read_text());out=Path(c['output']);r=json.loads((out/'alignment.json').read_text())
source=Path(c['svg_source']).read_bytes();assert source==(out/'source.svg').read_bytes()
a=ET.fromstring(source);b=ET.parse(out/'base.svg').getroot();assert a.attrib==b.attrib
original=list(a.iter());rendered=[e for child in list(b)[:-1] for e in child.iter()]
assert len(original)-1==len(rendered)
for x,y in zip(original[1:],rendered):assert x.tag==y.tag and x.attrib==y.attrib and (x.text or '').strip()==(y.text or '').strip()
roi=np.array(r['image_corner_display']);ext=np.array(r['extended_corner_display']);scale=r['display']['scale'];dist=np.linalg.norm(ext-roi,axis=1)/scale
assert np.allclose(dist,c['alignment']['extension_each_end_m']) and np.allclose(ext.mean(axis=0),roi.mean(axis=0))
crs=CRS.from_proj4(f"+proj=aeqd +lat_0={r['reference_latitude']} +lon_0={r['reference_longitude']} +datum=WGS84 +units=m");project=Transformer.from_crs(4326,crs,always_xy=True);errors=[]
for row in csv.DictReader((out/'projected.csv').open()):
 x,y=project.transform(float(row['longitude']),float(row['latitude']));errors.append(np.hypot(float(row['svg_x'])-(r['svg_origin'][0]+x*scale),float(row['svg_y'])-(r['svg_origin'][1]-y*scale)))
assert max(errors)<1e-7
result=dict(source_sha256=hashlib.sha256(source).hexdigest(),original_svg_elements_preserved=len(original),extension_corner_distances_m=dist.tolist(),extension_center_matches_observation=True,projected_observations=len(errors),maximum_projection_difference_svg_units=max(errors),limits='Validates use of supplied artwork and consistent scaling only; original calibration and OSM road alignment remain unverified')
(out/'svg-check.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
