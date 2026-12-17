"""Observed divider registration with a real surrounding OSM road network."""
import hashlib,importlib.util,json,xml.etree.ElementTree as ET
from pathlib import Path
import cv2,numpy as np
from pyproj import CRS,Transformer
from shapely.geometry import LineString,Point,box
from shapely.ops import unary_union
NS='http://www.w3.org/2000/svg';ET.register_namespace('',NS)

def make(cfg,tr,out,*,background_to_calibration=False):
 p=cfg['context'];elements=json.loads(Path(p['osm_cache']).read_text());target=next(e for e in elements if e.get('type')=='way' and str(e['id'])==str(p['target_osm_way']))
 lat,lon=tr.latitude_origin,tr.longitude_origin
 crs=CRS.from_proj4(f'+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m')
 forward=Transformer.from_crs(4326,crs,always_xy=True);inverse=Transformer.from_crs(crs,4326,always_xy=True)
 def geographic_uv(u,v):
  la,lo=(tr.aerial_to_geographic(*tr.image_to_aerial(u,v)) if background_to_calibration else tr.image_to_geographic(u,v));return np.array(forward.transform(lo,la))
 line=LineString([forward.transform(g['lon'],g['lat']) for g in target['geometry']])
 # Detect the video divider independently of vehicle positions.
 a=cfg['alignment'];cap=cv2.VideoCapture(cfg['video']);frames=[];times=np.linspace(0,cfg['duration_seconds']-1,a['median_samples'])
 for time in times:
  cap.set(cv2.CAP_PROP_POS_MSEC,float(time)*1000);ok,im=cap.read();assert ok;frames.append(im)
 cap.release();median=np.median(np.stack(frames),axis=0).astype(np.uint8)
 aerial=cv2.warpPerspective(median,np.array(tr.aerial_homography),(tr.aerial_width,tr.aerial_height));mask=cv2.inRange(cv2.cvtColor(aerial,cv2.COLOR_BGR2HSV),np.array(a['yellow_hsv_low']),np.array(a['yellow_hsv_high']))
 yy,xx=np.where(mask>0);med=np.median(xx);mad=np.median(np.abs(xx-med));mask[:,np.abs(np.arange(tr.aerial_width)-med)>a['mad_gate']*max(mad,1)]=0
 bands=[]
 for top in range(0,tr.aerial_height,a['band_rows']):
  y,x=np.where(mask[top:top+a['band_rows']]>0)
  if len(x)>=a['minimum_yellow_pixels']:bands.append([float(top+np.median(y)),float(np.median(x))])
 bands=np.array(bands);assert len(bands)>=a['minimum_bands'];divider=np.polyfit(bands[:,0],bands[:,1],1)
 source=[];destination=[]
 for y in bands[:,0]:
  q=geographic_uv(*tr.aerial_to_image(float(np.polyval(divider,y)),float(y)));source.append(q);destination.append(np.array(line.interpolate(line.project(Point(q))).coords[0]))
 source=np.array(source);destination=np.array(destination)
 # One rigid fit for the whole observed scene: no scaling, reflection, per-car snapping.
 ca=source.mean(axis=0);cb=destination.mean(axis=0);u,_,vt=np.linalg.svd((source-ca).T@(destination-cb));R=vt.T@u.T
 if np.linalg.det(R)<0:vt[-1]*=-1;R=vt.T@u.T
 t=cb-R@ca
 def registered(u,v):return R@geographic_uv(u,v)+t
 roi_m=np.array([registered(*q) for q in tr.image_control_points]);center=roi_m.mean(axis=0);half=np.max(np.abs(roi_m-center),axis=0)+p['minimum_margin_m']
 # Keep observation centered; optionally include the nearest named crossing so
 # the overview shows a real junction rather than merely a longer road strip.
 crossings=[];nodes=set(target['nodes'])
 for way in elements:
  tags=way.get('tags',{})
  if way.get('type')!='way' or not tags.get('name') or tags['name']==target['tags'].get('name'):continue
  for n in nodes&set(way.get('nodes',[])):
   g=target['geometry'][target['nodes'].index(n)];q=np.array(forward.transform(g['lon'],g['lat']));crossings.append((float(np.linalg.norm(q-center)),tags['name'],q))
 included=[]
 if p['include_nearest_named_crossroad'] and crossings:
  name=min(crossings,key=lambda x:x[0])[1]
  for _,n,q in crossings:
   if n==name:half=np.maximum(half,np.abs(q-center)+p['crossroad_context_margin_m']);included.append(n)
 clip=box(*(center-half),*(center+half))
 spec=importlib.util.spec_from_file_location('map2svg',cfg['map2svg']);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
 width_m=tr.physical_width_centimeters/100
 overrides={str(target['id']):{'width':width_m}}
 settings=mod.settings(dict(lat=lat,lon=lon,radius_m=cfg['map_margin_m'],title=cfg['site_name'],**cfg['map_settings'],overrides=overrides))
 settings['clip']=clip
 network=mod.build_network(elements,settings)
 # Yellow separation is not necessarily the midpoint between observed road edges.
 # Derive each side only from the four calibration corners, never vehicle extrema.
 far=(roi_m[0]+roi_m[1])/2;near=(roi_m[2]+roi_m[3])/2
 along=(far-near)/np.linalg.norm(far-near);right_axis=np.array([along[1],-along[0]])
 signed=[]
 for q in roi_m:
  foot=np.array(line.interpolate(line.project(Point(q))).coords[0]);signed.append(float(np.dot(q-foot,right_axis)))
 positive_half=max(signed);negative_half=-min(signed)
 assert positive_half>0 and negative_half>0
 half_by_side={'camera_right':positive_half,'camera_left':negative_half}
 for road in network['roads']:
  if road['osm_id']!=str(target['id']):continue
  sample=np.array(road['lanes'][0]['line'].interpolate(.5,normalized=True).coords[0]);foot=np.array(line.interpolate(line.project(Point(sample))).coords[0]);positive=np.dot(sample-foot,right_axis)>0
  desired=positive_half if positive else negative_half;factor=desired/sum(l['width'] for l in road['lanes'])
  for lane in road['lanes']:
   adjusted=[]
   for point in lane['line'].coords:
    q=np.array(point);foot=np.array(line.interpolate(line.project(Point(q))).coords[0]);adjusted.append(tuple(foot+(q-foot)*factor))
   lane['line']=LineString(adjusted);lane['width']*=factor
  road['width']=sum(l['width'] for l in road['lanes'])
 background_fit=None
 if background_to_calibration:
  # Move the complete background into the stored geographic frame. Never move vehicles.
  from shapely.affinity import affine_transform
  inverse_R=R.T;inverse_t=-inverse_R@t
  matrix=[inverse_R[0,0],inverse_R[0,1],inverse_R[1,0],inverse_R[1,1],*inverse_t]
  for road in network['roads']:
   for lane in road['lanes']:lane['line']=affine_transform(lane['line'],matrix)
  for lane in network['internal']:lane['line']=affine_transform(lane['line'],matrix)
  for junction in network['junctions'].values():junction['polygon']=affine_transform(junction['polygon'],matrix)
  background_fit=dict(rotation=inverse_R.tolist(),translation_m=inverse_t.tolist())
  R=np.eye(2);t=np.zeros(2)
  roi_m=np.array([registered(*q) for q in tr.image_control_points]);center=roi_m.mean(axis=0)
  half=np.max(np.abs(roi_m-center),axis=0)+p['minimum_margin_m'];clip=box(*(center-half),*(center+half));settings['clip']=clip
 svg=mod.render_svg(network,settings)
 (out/'osm-source.net.xml').write_text(network['net_xml'])
 x0,y0,x1,y1=clip.bounds;scale=min(1100/(x1-x0),780/(y1-y0));w=(x1-x0)*scale+60;h=(y1-y0)*scale+160
 def xy(u,v):
  x,y=registered(u,v);return [float(30+(x-x0)*scale),float(110+(y1-y)*scale)]
 roi=[xy(*q) for q in tr.image_control_points]
 root=ET.fromstring(svg)
 # Do not represent inferred SUMO white markings as observed lane geometry.
 if not p['show_inferred_lane_markings']:
  for group in root.iter():
   if group.get('id')=='sumo-lane-markings':
    for element in list(group):
     if element.get('stroke-dasharray'):group.remove(element)
   if group.get('id') in ('schematic-facilities','sumo-connections'):group.set('display','none')
 g=ET.SubElement(root,f'{{{NS}}}g',{'id':'observed-region','font-family':'Noto Sans CJK TC,sans-serif'})
 ET.SubElement(g,f'{{{NS}}}polygon',{'points':' '.join(f'{x:.3f},{y:.3f}' for x,y in roi),'fill':'#0089c7','fill-opacity':'.06','stroke':'#0089c7','stroke-width':'1.5','stroke-dasharray':'5 4'})
 for name,pair in [('遠端',(0,1)),('近端',(2,3))]:
  q=np.mean([roi[i] for i in pair],axis=0);ET.SubElement(g,f'{{{NS}}}text',{'x':str(q[0]+10),'y':str(q[1]-4),'font-size':'11','fill':'#007eab','stroke':'white','stroke-width':'.2'}).text=name
 surface=unary_union([lane['line'].buffer(lane['width']/2) for road in network['roads'] if road['osm_id']==str(target['id']) for lane in road['lanes']])
 from road_boundary import apply as apply_boundary
 surface,boundary_report=apply_boundary(root,network,roi_m,target['id'],clip,dict(scale=scale,x0=x0,y1=y1))
 # Verify against the actual SUMO center-divider geometry that is rendered.
 dividers=[];lookup={r['id']:r for r in network['roads']}
 for road in network['roads']:
  if road['osm_id']!=str(target['id']) or road['id'].startswith('-'):continue
  opposite=lookup.get('-'+road['id'])
  if opposite:
   lane=sorted(road['lanes'],key=lambda l:l['index'])[-1];dividers.append(lane['line'].offset_curve(lane['width']/2))
 divider_geom=unary_union(dividers);assert not divider_geom.is_empty
 qmapped=source@R.T+t;residual=[divider_geom.distance(Point(q)) for q in qmapped]
 actual_margins=[float(roi_m[:,0].min()-x0),float(x1-roi_m[:,0].max()),float(roi_m[:,1].min()-y0),float(y1-roi_m[:,1].max())]
 assert min(actual_margins)>=p['minimum_margin_m']-1e-6
 report=dict(method='rigid registration of observed yellow divider to OSM centerline; one common transform for all observations',reference_example=cfg['svg_source'],example_used_as_location=False,source_osm_sha256=hashlib.sha256(Path(p['osm_cache']).read_bytes()).hexdigest(),target_way=target['id'],target_road=target['tags'].get('name'),image_corner_display=roi,image_corner_map_m=roi_m.tolist(),clip_bounds_m=list(clip.bounds),minimum_margin_m=p['minimum_margin_m'],actual_margins_west_east_south_north_m=actual_margins,nearest_crossroad_included=sorted(set(included)),map_center_m=center.tolist(),observed_width_m=width_m,rendered_half_widths_m=half_by_side,observed_length_m=tr.physical_height_centimeters/100,road_width_source='existing calibration width; experimental road override only',lane_marking_status='actual surveyed/digitized markings missing; generated white markings suppressed',total_lanes=None,lane_source=p['lane_source'],fit=dict(rotation=R.tolist(),translation_m=t.tolist(),rotation_degrees=float(np.degrees(np.arctan2(R[1,0],R[0,0]))),determinant=float(np.linalg.det(R)),divider_aerial=divider.tolist(),source_ground_m=source.tolist(),registered_ground_m=qmapped.tolist(),rendered_divider_median_distance_m=float(np.median(residual)),rendered_divider_max_distance_m=float(max(residual))),display=dict(scale=scale,x0=x0,y1=y1,offset_x=30,offset_y=110,zoom=1),origin_lat=lat,origin_lon=lon,road_surface_wkt=surface.wkt,rendered_divider_wkt=divider_geom.wkt,road_names=sorted({r['name'] for r in network['roads']}),limitations='Visual rigid alignment and width override are experimental. Longitudinal origin inherits existing calibration; absolute geolocation is not independently surveyed. No production data changed.')
 report['road_boundary']=boundary_report
 if background_fit is not None:
  report.update(method='Stored geographic coordinates unchanged; entire background rigidly registered to video yellow divider',background_registration=background_fit,north_up=True)
 return ET.tostring(root,encoding='unicode'),roi,w,h,xy,report
