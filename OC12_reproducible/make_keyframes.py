"""Evidence figure from actual automatic outputs, with no box correction."""
import argparse
import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from render_result import dashed,COLORS,FONT

ROOT=Path(__file__).resolve().parent
parser=argparse.ArgumentParser()
parser.add_argument('--video',default='kao1.mp4')
parser.add_argument('--tracks',default='outputs/final/appearance.json')
parser.add_argument('--out',default='outputs/OC12_keyframes.png')
args=parser.parse_args()
rows=json.loads(Path(args.tracks).read_text())
video=Path(args.video)
cap=cv2.VideoCapture(str(video))
samples=[(9,'初始 OC12'),(57,'部分遮擋，保留同一目標'),(58,'暫失一幀，僅預測位置'),
         (59,'自動接回 OC12'),(66,'重新露出，身分持續一致'),(194,'最後可靠配對，遠處目標已很小')]
width,height=1280,1260
canvas=Image.new('RGB',(width,height),(13,22,37))
d=ImageDraw.Draw(canvas)
font=ImageFont.truetype(FONT,24);small=ImageFont.truetype(FONT,18)
d.text((24,12),'OC12 遮擋追蹤｜實際影片與自動輸出',font=ImageFont.truetype(FONT,32),fill='white')
d.text((24,58),'YOLOv10n＋OSNet＋運動約束；僅 0.9 秒人工選取初始目標',font=small,fill=(190,204,226))
for j,(fi,title) in enumerate(samples):
    cap.set(cv2.CAP_PROP_POS_FRAMES,fi)
    ok,bgr=cap.read()
    if not ok:raise RuntimeError(fi)
    r=rows[fi];b=np.array(r['bbox'],float)
    cx,cy=(b[:2]+b[2:])/2
    bh=b[3]-b[1]
    crop_h=max(120, min(420,bh*1.7))
    crop_w=crop_h*620/300
    left=np.clip(cx-crop_w/2,0,1270-crop_w)
    top=np.clip(cy-crop_h*.45,0,720-crop_h)
    left,top,crop_w,crop_h=map(int,[left,top,crop_w,crop_h])
    crop=Image.fromarray(cv2.cvtColor(bgr[top:top+crop_h,left:left+crop_w],cv2.COLOR_BGR2RGB)).resize((620,300))
    dr=ImageDraw.Draw(crop)
    bb=((b[0]-left)*620/crop_w,(b[1]-top)*300/crop_h,(b[2]-left)*620/crop_w,(b[3]-top)*300/crop_h)
    color=COLORS[r['state']]
    if r['state']=='PREDICTED':dashed(dr,bb,color,width=3)
    else:dr.rectangle(bb,outline=color,width=3)
    label='OC12?' if r['state']=='PREDICTED' else 'OC12'
    ly=max(0,bb[1]-28)
    dr.rectangle((bb[0],ly,bb[0]+82,ly+27),fill=(13,22,37))
    dr.text((bb[0]+3,ly-1),label,font=small,fill=color)
    x=20+(j%2)*640;y=105+(j//2)*370
    d.text((x,y),f'{fi/10:.1f} 秒｜{title}',font=font,fill=color)
    canvas.paste(crop,(x,y+40))
    if r['detection_confidence'] is None:
        desc='沒有接受新的偵測配對；虛線不是實際觀測'
    else:
        desc=f"偵測分數 {r['detection_confidence']:.3f}"
        if r['appearance_similarity'] is not None:
            desc+=f"　外觀配對分數 {r['appearance_similarity']:.3f}"
    d.text((x,y+344),desc,font=small,fill=(190,204,226))
d.text((24,1225),'各格為裁切放大，非同比例。外觀分數不代表正確機率；19.5 秒後沒有可靠配對。',font=small,fill=(200,211,229))
out=Path(args.out)
out.parent.mkdir(parents=True,exist_ok=True)
canvas.save(out)
cap.release()
print(out)
