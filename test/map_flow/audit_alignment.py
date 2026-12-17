"""Display supplied four-point correspondence without changing it."""
import argparse,csv,json,sys
from pathlib import Path
import cv2,numpy as np
from PIL import Image,ImageDraw,ImageFont
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'aerialdata'))
from geocord import RoadTransformation
p=argparse.ArgumentParser();p.add_argument('config');a=p.parse_args();cfg=json.loads(Path(a.config).read_text());out=Path(cfg['output'])
summary=json.loads((out/'summary.json').read_text());rows=list(csv.DictReader((out/'projected.csv').open()));counts={}
for r in rows:counts[int(r['frame'])]=counts.get(int(r['frame']),0)+1
frame=max(counts,key=counts.get)
raw=list(csv.DictReader((Path(cfg['tracking'])/'trajectories.csv').open()));raw=[r for r in raw if int(r['frame'])==frame and r['vehicle_id']]
points=[(cfg['image'][k]['x'],cfg['image'][k]['y']) for k in ('lt','rt','rb','lb')]
geo=[(cfg['geo'][k]['latitude'],cfg['geo'][k]['longitude']) for k in ('lte','rte','rbe','lbe')]
tr=RoadTransformation.from_control_points(points,geo)
cap=cv2.VideoCapture(cfg['video']);cap.set(cv2.CAP_PROP_POS_FRAMES,frame);ok,source=cap.read();assert ok;cap.release()
rect=cv2.warpPerspective(source,np.array(tr.aerial_homography),(tr.aerial_width,tr.aerial_height))
# Read the exact transform/ROI used by the existing player; no newly estimated map fit.
text=(out/'index.html').read_text();payload=json.loads(text.split('const D=',1)[1].split(';const canvas=',1)[0]);roi=payload['roi']
base=cv2.imread(str(out/'base.png'))
canvas=Image.new('RGB',(1800,1100),'#eef2f6');draw=ImageDraw.Draw(canvas);font=ImageFont.truetype(cfg['font_path'],22);small=ImageFont.truetype(cfg['font_path'],18)
colors=[(240,150,0),(0,150,60),(150,50,180),(0,100,240)]
images=[source,rect,base];layouts=[(15,150,960,800),(995,150,250,800),(1260,150,520,800)]
transforms=[]
for img,(x,y,w,h) in zip(images,layouts):
 ratio=min(w/img.shape[1],h/img.shape[0]);nw,nh=round(img.shape[1]*ratio),round(img.shape[0]*ratio);x+=(w-nw)//2;y+=(h-nh)//2
 canvas.paste(Image.fromarray(cv2.cvtColor(img,cv2.COLOR_BGR2RGB)).resize((nw,nh)),(x,y));transforms.append((x,y,ratio))
def place(panel,pt):
 x,y,s=transforms[panel];return x+pt[0]*s,y+pt[1]*s
rectpts=[tr.image_to_aerial(*p) for p in points]
for panel,poly in enumerate([points,rectpts,roi]):
 pp=[place(panel,p) for p in poly];draw.line(pp+[pp[0]],fill='#008ac2',width=3)
 for i,p in enumerate(pp):
  col=colors[i];draw.ellipse((p[0]-6,p[1]-6,p[0]+6,p[1]+6),fill=col,outline='white',width=2);draw.text((p[0]+7,p[1]-25),'ABCD'[i],font=font,fill=col,stroke_width=1,stroke_fill='white')
 near=tuple((pp[2][j]+pp[3][j])/2 for j in (0,1));far=tuple((pp[0][j]+pp[1][j])/2 for j in (0,1));start=tuple(.7*near[j]+.3*far[j] for j in (0,1));end=tuple(.3*near[j]+.7*far[j] for j in (0,1));draw.line([start,end],fill='red',width=4)
 v=np.array(end)-np.array(start);v=v/np.linalg.norm(v);normal=np.array([-v[1],v[0]]);draw.polygon([tuple(end),tuple(np.array(end)-v*16+normal*7),tuple(np.array(end)-v*16-normal*7)],fill='red')
for row in raw:
 uv=(float(row['bottom_center_x_px']),float(row['bottom_center_y_px']));pid=int(row['vehicle_id']);mapped=next((r for r in payload['frames'][frame] if r[0]==pid),None)
 if not mapped:continue
 for panel,pt in enumerate([uv,tr.image_to_aerial(*uv),mapped[1:3]]):
  x,y=place(panel,pt);draw.ellipse((x-3,y-3,x+3,y+3),fill='#ff9e00');label=str(pid);b=draw.textbbox((x+5,y-14),label,font=small);draw.rectangle((b[0]-2,b[1]-2,b[2]+2,b[3]+2),fill='#ca2028',outline='white',width=1);draw.text((x+5,y-14),label,font=small,fill='white')
draw.text((20,15),cfg['site_name']+'｜四點對應核對（遠端朝上，地理點未改）',font=font,fill='#183746')
draw.text((20,52),'A=遠左 lt　B=遠右 rt　C=近右 rb　D=近左 lb；紅箭頭一律表示「近端 → 遠端」。',font=small,fill='#334553')
for text,x in [('原影片：角點與觀測點',20),('影像展平：遠端朝上',990),('黃線對齊示意圖',1280)]:draw.text((x,110),text,font=small,fill='#183746')
draw.text((20,970),'顯示座標：A/B（遠端）在上、C/D（近端）在下；左右側保留。原始地理點未交換。',font=font,fill='#9e2020')
draw.text((20,1010),'影像、觀測點、黃線共用同一轉換；原始 OSM 仍未對齊，不以回投影誤差宣稱地理驗收。',font=small,fill='#334553')
canvas.save(out/'alignment-audit.jpg')
(out/'alignment-audit.json').write_text(json.dumps(dict(frame=frame,labels=dict(zip('ABCD',['lt/far-left','rt/far-right','rb/near-right','lb/near-left'])),image_points=points,geographic_points_latlon=geo,status='camera_plane_alignment_checked_geographic_alignment_unresolved'),indent=2))
print('Saved alignment-audit.jpg and alignment-audit.json')
