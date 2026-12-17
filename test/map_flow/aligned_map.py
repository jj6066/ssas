"""Camera-oriented experimental road layer; OSM remains a separate reference."""
import base64,html,json
from pathlib import Path
import cv2,numpy as np

def uri(im):
 ok,b=cv2.imencode('.png',im);assert ok
 return 'data:image/png;base64,'+base64.b64encode(b).decode()

def make(cfg,tr,old_roi,old_svg,out):
 p=cfg['alignment'];cap=cv2.VideoCapture(cfg['video']);images=[]
 times=np.linspace(0,cfg['duration_seconds']-1,p['median_samples'])
 for t in times:
  cap.set(cv2.CAP_PROP_POS_MSEC,float(t)*1000);ok,im=cap.read();assert ok;images.append(im)
 cap.release();median=np.median(np.stack(images),axis=0).astype(np.uint8)
 aw,ah=tr.aerial_width,tr.aerial_height
 aerial=cv2.warpPerspective(median,np.array(tr.aerial_homography),(aw,ah))
 hsv=cv2.cvtColor(aerial,cv2.COLOR_BGR2HSV);mask=cv2.inRange(hsv,np.array(p['yellow_hsv_low']),np.array(p['yellow_hsv_high']))
 yy,xx=np.where(mask>0);med=np.median(xx);mad=np.median(np.abs(xx-med));mask[:,np.abs(np.arange(aw)-med)>p['mad_gate']*max(mad,1)]=0
 bands=[]
 for top in range(0,ah,p['band_rows']):
  y,x=np.where(mask[top:top+p['band_rows']]>0)
  if len(x)<p['minimum_yellow_pixels']:continue
  lo,hi=np.percentile(x,p['edge_percentiles']);bands.append([float(top+np.median(y)),float(lo),float(hi)])
 bands=np.array(bands);assert len(bands)>=p['minimum_bands'],'Insufficient divider evidence'
 left=np.polyfit(bands[:,0],bands[:,1],1);right=np.polyfit(bands[:,0],bands[:,2],1);middle=(left+right)/2
 meters_per_pixel=tr.grid_centimeters/100
 extension=p['extension_each_end_m']/meters_per_pixel
 scale=p['road_display_height']/((ah-1)+2*extension);w=p['canvas_width'];h=p['canvas_height']
 ox=(w-(aw-1)*scale)/2;road_top=p['road_offset_y'];oy=road_top+extension*scale
 road_bottom=road_top+p['road_display_height'];observation_bottom=oy+(ah-1)*scale
 def point(u,v):
  x,y=tr.image_to_aerial(u,v);return [ox+x*scale,oy+y*scale]
 roi=[point(*i) for i in tr.image_control_points]
 # OSM raster is transformed by the same geographic four corners, independently
 # of observed road geometry. It is intentionally NOT snapped to the yellow line.
 import cairosvg
 oldpng=cairosvg.svg2png(bytestring=old_svg.encode());old=cv2.imdecode(np.frombuffer(oldpng,np.uint8),cv2.IMREAD_COLOR)
 H=cv2.getPerspectiveTransform(np.float32(old_roi),np.float32(roi))
 osm=cv2.warpPerspective(old,H,(w,h),borderValue=(255,255,255))
 cv2.imwrite(str(out/'osm-camera-reference.png'),osm)
 cv2.imwrite(str(out/'median-aerial.jpg'),aerial);cv2.imwrite(str(out/'yellow-mask.png'),mask)
 def sx(x):return ox+x*scale
 def sy(y):return oy+y*scale
 ys=[-extension,ah-1+extension];edges=[(sx(np.polyval(left,y)),sy(y)) for y in ys]+[(sx(np.polyval(right,y)),sy(y)) for y in reversed(ys)]
 path='M '+' L '.join(f'{x:.3f},{y:.3f}' for x,y in edges)+' Z'
 common=f'<text x="24" y="32" font-size="22" font-weight="bold">{html.escape(cfg["site_name"])}</text><text x="24" y="60" font-size="14">遠端朝上 · lt / rt；近端朝下 · lb / rb</text>'
 svg=f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><rect width="100%" height="100%" fill="white"/><defs><pattern id="divider-hatch" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(35)"><path d="M 0 0 V 9" stroke="#e7b823" stroke-width="2"/></pattern></defs><g font-family="Noto Sans CJK TC,sans-serif">{common}<g id="observed-road"><rect x="{ox}" y="{road_top}" width="{(aw-1)*scale}" height="{p['road_display_height']}" fill="#edf0f3" stroke="#60747e" stroke-width="2"/><rect x="{ox}" y="{oy}" width="{(aw-1)*scale}" height="{(ah-1)*scale}" fill="#f8fbff"/><path d="{path}" fill="url(#divider-hatch)" stroke="#e3b51a" stroke-width="2"/><rect x="{ox}" y="{oy}" width="{(aw-1)*scale}" height="{(ah-1)*scale}" fill="none" stroke="#0089c7" stroke-width="2" stroke-dasharray="7 5"/><text x="{ox+(aw-1)*scale+18}" y="{(road_top+oy)/2}" font-size="15">遠端延伸 {p['extension_each_end_m']:g} m</text><text x="{ox+(aw-1)*scale+18}" y="{(observation_bottom+road_bottom)/2}" font-size="15">近端延伸 {p['extension_each_end_m']:g} m</text><text x="24" y="{(oy+observation_bottom)/2}" font-size="15">觀察區域</text><text x="24" y="{(oy+observation_bottom)/2+24}" font-size="13">{(ah-1)*meters_per_pixel:.2f} m</text><text x="24" y="{h-65}" font-size="13">藍框：觀察區域；兩端各延伸 {p['extension_each_end_m']:g} m</text><text x="24" y="{h-42}" font-size="13">延伸區為道路示意，沒有新增車輛觀測</text></g><g id="osm-reference" style="display:none"><image href="{uri(osm)}" width="{w}" height="{h}"/>{common}<text x="24" y="{h-42}" font-size="13">原始 OSM 推估底圖（尚未對齊）</text><a href="https://www.openstreetmap.org/copyright"><text x="24" y="{h-20}" font-size="11">© OpenStreetMap contributors · ODbL · SUMO</text></a></g><g id="image-reference" style="display:none"><image href="{uri(aerial)}" x="{ox}" y="{oy}" width="{(aw-1)*scale}" height="{(ah-1)*scale}"/></g>'''
 for label,(x,y) in zip(['lt 遠左','rt 遠右','rb 近右','lb 近左'],roi):
  anchor='end' if label.startswith(('rt','rb')) else 'start';dy=-10 if label.startswith(('lt','rt')) else 25
  svg+=f'<text x="{x}" y="{y+dy}" text-anchor="{anchor}" font-size="15">{label}</text>'
 svg+='</g></svg>'
 # In-sample marking-fit diagnostics only; not geographic accuracy evidence.
 # No adjustment of vehicle coordinates using the fitted divider.
 residual=[]
 for y,lo,hi in bands:residual.append(float(abs((lo+hi)/2-np.polyval(middle,y))))
 report=dict(method='image_to_aerial shared by imagery, observations, and yellow divider; no geographic point swaps',source_times_seconds=times.tolist(),image_corner_display=roi,divider_left_aerial=left.tolist(),divider_right_aerial=right.tolist(),divider_middle_aerial=middle.tolist(),detected_bands=bands.tolist(),fit_residual_median_pixels=float(np.median(residual)),fit_residual_max_pixels=float(max(residual)),detected_y_range=[float(bands[0,0]),float(bands[-1,0])],display=dict(scale=scale,offset_x=ox,offset_y=oy,road_top=road_top,road_bottom=road_bottom,meters_per_aerial_pixel=meters_per_pixel,extension_each_end_m=p['extension_each_end_m'],observed_length_m=(ah-1)*meters_per_pixel,total_length_m=((ah-1)+2*extension)*meters_per_pixel),limitations='Fitted road marking, not independent geographic validation; outer frame is calibration ROI, not surveyed curbs')
 (out/'alignment.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 return svg,roi,w,h,point,report
