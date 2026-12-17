"""Use calibrated road edges inside the observed longitudinal interval."""
import xml.etree.ElementTree as ET
import numpy as np
from shapely.geometry import Polygon,LineString
from shapely.ops import unary_union
NS='http://www.w3.org/2000/svg'

def apply(root,network,roi,target_id,clip,display):
 target=unary_union([lane['line'].buffer(lane['width']/2,cap_style=2) for road in network['roads'] if road['osm_id']==str(target_id) for lane in road['lanes']])
 other=[lane['line'].buffer(lane['width']/2,cap_style=2) for road in network['roads'] if road['osm_id']!=str(target_id) for lane in road['lanes']]
 # Cut only the target corridor between the exact far/near calibration edges.
 # The lateral extension comes from map extent; no vehicle locations influence it.
 p=np.array(roi);span=np.linalg.norm(np.array(clip.bounds[2:])-np.array(clip.bounds[:2]))+target.length
 far=(p[1]-p[0])/np.linalg.norm(p[1]-p[0]);near=(p[2]-p[3])/np.linalg.norm(p[2]-p[3])
 strip=Polygon([p[0]-far*span,p[1]+far*span,p[2]+near*span,p[3]-near*span])
 corrected=target.difference(strip).union(Polygon(p))
 surface=unary_union([corrected,*other,*[j['polygon'] for j in network['junctions'].values()]])
 def pieces(g,kind):
  if g.geom_type==kind:return [g]
  return [x for child in getattr(g,'geoms',[]) for x in pieces(child,kind)]
 def path(line,close=False):
  d=display
  return 'M '+' L '.join(f"{30+(x-d['x0'])*d['scale']:.10f},{110+(d['y1']-y)*d['scale']:.10f}" for x,y in line.coords)+(' Z' if close else '')
 def polygon(g):return ' '.join(path(p.exterior,True)+' '+' '.join(path(r,True) for r in p.interiors) for p in pieces(g,'Polygon'))
 visible=surface.intersection(clip)
 road_clip=next(e for e in root.iter() if e.get('id')=='road')
 for e in list(road_clip):road_clip.remove(e)
 ET.SubElement(road_clip,f'{{{NS}}}path',{'d':polygon(visible),'fill-rule':'evenodd'})
 scene=next(e for e in root.iter() if e.get('clip-path')=='url(#viewport)')
 for e in list(scene):
  if e.tag==f'{{{NS}}}path' and (e.get('fill')=='#fcfcfc' or e.get('stroke')=='#222'):scene.remove(e)
 fill=ET.Element(f'{{{NS}}}path',{'id':'calibrated-road-surface','d':polygon(visible),'fill':'#fcfcfc','fill-rule':'evenodd'});scene.insert(0,fill)
 outline=ET.Element(f'{{{NS}}}path',{'id':'calibrated-road-boundary','d':' '.join(path(line) for line in pieces(surface.boundary.intersection(clip),'LineString')),'fill':'none','stroke':'#222','stroke-width':str(.25*display['scale'])});scene.insert(1,outline)
 return corrected,dict(source='Shared calibration four-corner polygon inside observation; existing OSM corridor outside',left_edge_wkt=LineString([p[0],p[3]]).wkt,right_edge_wkt=LineString([p[1],p[2]]).wkt,rendered_boundary_wkt=surface.boundary.wkt)
