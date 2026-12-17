"""Offline map2svg + saved observations. All case settings come from JSON."""
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'.deps'))
sys.path.insert(0,str(HERE.parents[1]/'aerialdata'))
import argparse,csv,json,hashlib,importlib.util,math,subprocess,html
import numpy as np
import cv2
from geocord import RoadTransformation

def sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()

def main():
 p=argparse.ArgumentParser();p.add_argument('config');a=p.parse_args()
 cfg=json.loads(Path(a.config).read_text());out=Path(cfg['output']);out.mkdir(parents=True,exist_ok=True)
 manifest=json.loads((out/'persisted-source.json').read_text())
 assert sha(cfg['video'])==manifest['checksum_sha256'],'Source video differs from persisted run'
 source_path=out/'persisted-observations.csv'
 assert sha(source_path)==manifest['csv_sha256'],'Snapshot changed'
 source_rows=list(csv.DictReader(source_path.open()))
 from persisted_map import make
 svg,roi,w,h,geo_xy,alignment=make(cfg,source_rows,out)
 result={'roads':[]}
 (out/'alignment.json').write_text(json.dumps(alignment,ensure_ascii=False,indent=2))
 (out/'base.svg').write_text(svg)
 fps=float(manifest['fps']);count=manifest['requested_frames'];frames=[[] for _ in range(count)];allrows=[];outside=0
 for row in source_rows:
  frame=int(row['frameid']);vid=int(row['vehicle_id']);la=float(row['latitude']);lo=float(row['longitude']);sx,sy=geo_xy(la,lo)
  frames[frame].append([vid,round(sx,6),round(sy,6),int(row['classid']),float(row['bottom_center_x_px']),float(row['bottom_center_y_px'])])
  allrows.append(dict(observation_id=row['observation_id'],frame=frame,media_seconds=row['image_time_seconds'],physical_time_seconds=row['physical_time_seconds'],vehicle_id=vid,latitude=row['latitude'],longitude=row['longitude'],svg_x=sx,svg_y=sy))
 with (out/'projected.csv').open('w') as f:
  writer=csv.DictWriter(f,fieldnames=list(allrows[0]));writer.writeheader();writer.writerows(allrows)
 from motion import enrich
 enrich(frames,fps,alignment['display']['scale'],cfg['motion_display'])
 stored={(int(r['frameid']),int(r['vehicle_id'])):r for r in source_rows}
 for f,items in enumerate(frames):
  for item in items:
   row=stored[(f,item[0])];item.extend([float(row['latitude']),float(row['longitude'])])
 from presentation import orient
 svg,roi,w,h,presentation=orient(svg,roi,w,h,frames,alignment)
 (out/'presentation.json').write_text(json.dumps(presentation,indent=2))
 (out/'base.svg').write_text(svg)
 payload=dict(frames=frames,fps=fps,roi=roi,width=w,height=h,radius=cfg['marker_radius_px'],font=cfg['label_font_px'],zoom=cfg['svg_zoom'],presentation=presentation)
 template=(HERE/'player.html').read_text();(out/'index.html').write_text(template.replace('__TITLE__',html.escape(cfg['site_name'])).replace('__SVG__',svg).replace('__DATA__',json.dumps(payload,separators=(',',':'))))
 (out/'raw-geographic.html').write_text((out/'index.html').read_text())
 import cairosvg
 cairosvg.svg2png(bytestring=svg.encode(),write_to=str(out/'base.png'))
 base=cv2.imread(str(out/'base.png'));bh,bw=base.shape[:2]
 from PIL import Image,ImageDraw,ImageFont
 font=ImageFont.truetype(cfg['font_path'],18)
 rw,rh=cfg['render_size'];video_fps=cfg['render_fps']
 ff=subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','bgr24','-s',f'{rw}x{rh}','-r',str(video_fps),'-i','-','-an','-c:v','libx264','-preset','fast','-crf','23','-pix_fmt','yuv420p','-movflags','+faststart',str(out/'preview.mp4')],stdin=subprocess.PIPE)
 def label(im,x,y,s):
  size=cv2.getTextSize(s,cv2.FONT_HERSHEY_SIMPLEX,.38,1)[0];cv2.rectangle(im,(x,y-size[1]-4),(x+size[0]+4,y+3),(30,30,200),-1);cv2.rectangle(im,(x,y-size[1]-4),(x+size[0]+4,y+3),(255,255,255),1);cv2.putText(im,s,(x+2,y),cv2.FONT_HERSHEY_SIMPLEX,.38,(255,255,255),1,cv2.LINE_AA)
 total=math.ceil(count/fps*video_fps)
 sample= max(range(count),key=lambda f:len(frames[f]))
 for i in range(total):
  f=min(count-1,round(i*fps/video_fps));# No source-video panel; only map observations are rendered.
  # Preserve the supplied SVG aspect ratio; no birdseye image panel.
  mapim=base.copy();cv2.polylines(mapim,[np.array(roi,dtype=np.int32)],True,(210,130,0),2)
  for vid,x,y,cls,u,v,heading,trail,latitude,longitude in frames[f]:
   cv2.circle(mapim,(round(x),round(y)),cfg['marker_radius_px'],(0,150,240),-1);label(mapim,round(x)+7,round(y),str(vid))
   if len(trail)>1:cv2.polylines(mapim,[np.array(trail,dtype=np.int32)],False,(0,150,240),1)
   if heading is not None:
    tip=(round(x+12*math.cos(heading)),round(y+12*math.sin(heading)));cv2.arrowedLine(mapim,(round(x),round(y)),tip,(0,110,220),2,tipLength=.45)
  canvas=np.full((rh,rw,3),245,np.uint8)
  # Fit the observation bounds uniformly; crop surrounding map, never stretch it.
  bounds=np.array(roi);lo=bounds.min(axis=0);hi=bounds.max(axis=0);pad=cfg['label_font_px']*2
  ratio=min(rw/(hi[0]-lo[0]+pad*2),rh/(hi[1]-lo[1]+pad*2));center=(lo+hi)/2
  matrix=np.array([[ratio,0,rw/2-center[0]*ratio],[0,ratio,rh/2-center[1]*ratio]])
  canvas=cv2.warpAffine(mapim,matrix,(rw,rh),borderValue=(255,255,255))
  pil=Image.fromarray(cv2.cvtColor(canvas,cv2.COLOR_BGR2RGB))
  ImageDraw.Draw(pil).text((18,rh-30),f"路段方位（正北0°）：往遠端 {presentation['road_bearing_degrees']:.1f}° ／ 往近端 {presentation['reverse_bearing_degrees']:.1f}°",font=font,fill='#53616c')
  canvas=cv2.cvtColor(np.array(pil),cv2.COLOR_RGB2BGR);ff.stdin.write(canvas.tobytes())
  if i==round(sample/fps*video_fps):cv2.imwrite(str(out/'preview.jpg'),canvas)
 ff.stdin.close();assert ff.wait()==0
 summary=dict(config=cfg,source=manifest,frames=count,observations=len(allrows),ids=len({r['vehicle_id'] for r in allrows}),outside_roi_excluded=0,render_frames=total,render_fps=video_fps,svg_transform=alignment['display'],alignment=alignment,limitations=['Stored coordinate lineage verified; original geographic calibration and OSM geometry require independent validation'])
 (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps({k:summary[k] for k in ('frames','observations','ids','outside_roi_excluded','render_frames')}))
if __name__=='__main__':main()
