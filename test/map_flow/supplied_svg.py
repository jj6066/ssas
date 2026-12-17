"""Use a supplied map2svg asset unchanged; infer its declared geographic frame."""
import hashlib,re,xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from pyproj import CRS,Transformer
NS='http://www.w3.org/2000/svg'
ET.register_namespace('',NS)

def make(cfg,tr,out):
 source=Path(cfg['svg_source']);raw=source.read_bytes();root=ET.fromstring(raw)
 assert not any(e.tag.rsplit('}',1)[-1] in ('script','foreignObject') for e in root.iter())
 (out/'source.svg').write_bytes(raw)
 vx,vy,w,h=map(float,root.attrib['viewBox'].split());assert vx==0 and vy==0
 texts=[''.join(e.itertext()) for e in root.iter() if e.tag==f'{{{NS}}}text']
 location=next(t for t in texts if 'SUMO netconvert ·' in t)
 lat,lon=map(float,re.search(r'·\s*([-\d.]+),\s*([-\d.]+)',location).groups())
 bar=next(e for e in root.iter() if e.tag==f'{{{NS}}}path' and e.get('d','').startswith('M 30 88 h '))
 px=float(re.search(r' h ([\d.]+)',bar.get('d')).group(1));meters=float(next(t for t in texts if re.fullmatch(r'[\d.]+ m',t)).split()[0]);scale=px/meters
 viewport=next(e for e in root.iter() if e.get('id')=='viewport');path=next(iter(viewport)).get('d');coords=np.array([tuple(map(float,p)) for p in re.findall(r'([-\d.]+),([-\d.]+)',path)]);origin=(coords.min(axis=0)+coords.max(axis=0))/2
 crs=CRS.from_proj4(f'+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m')
 project=Transformer.from_crs(4326,crs,always_xy=True)
 def xy(u,v):
  la,lo=tr.image_to_geographic(u,v);x,y=project.transform(lo,la);return [float(origin[0]+x*scale),float(origin[1]-y*scale)]
 roi=np.array([xy(*p) for p in tr.image_control_points]);near=(roi[2]+roi[3])/2;far=(roi[0]+roi[1])/2;axis=near-far;axis/=np.linalg.norm(axis);extension=cfg['alignment']['extension_each_end_m']
 extended=roi.copy();extended[:2]-=axis*extension*scale;extended[2:]+=axis*extension*scale
 g=ET.SubElement(root,f'{{{NS}}}g',{'id':'observation-overlay','font-family':'Noto Sans CJK TC,sans-serif'})
 def poly(points,color,dash):
  ET.SubElement(g,f'{{{NS}}}polygon',{'points':' '.join(f'{x:.4f},{y:.4f}' for x,y in points),'fill':'none','stroke':color,'stroke-width':'1.3','stroke-dasharray':dash})
 poly(extended,'#a1acb4','3 4');poly(roi,'#0089c7','5 3')
 for name,pt in [('遠端',far),('近端',near)]:
  ET.SubElement(g,f'{{{NS}}}text',{'x':str(pt[0]+10),'y':str(pt[1]-5),'font-size':'11','fill':'#007cb2','stroke':'white','stroke-width':'.3'}).text=name
 for name,pt in [(f'延伸 {extension:g} m',(extended[0]+extended[1]+roi[0]+roi[1])/4),(f'延伸 {extension:g} m',(extended[2]+extended[3]+roi[2]+roi[3])/4)]:
  ET.SubElement(g,f'{{{NS}}}text',{'x':str(pt[0]+18),'y':str(pt[1]),'font-size':'10','fill':'#667580'}).text=name
 report=dict(method='supplied SVG unchanged geometry; image to existing geographic calibration to supplied map frame',source=str(source),source_sha256=hashlib.sha256(raw).hexdigest(),reference_latitude=lat,reference_longitude=lon,meters_per_svg_unit=1/scale,svg_origin=origin.tolist(),image_corner_display=roi.tolist(),extended_corner_display=extended.tolist(),viewbox=[0,0,w,h],display=dict(scale=scale,offset_x=float(origin[0]),offset_y=float(origin[1]),extension_each_end_m=extension,zoom=cfg['svg_zoom']),limitations='Geographic frame reconstructed from rounded SVG subtitle and scale bar; no snapping or road-width correction; absolute registration remains unverified')
 return ET.tostring(root,encoding='unicode'),roi.tolist(),w,h,xy,report
