"""Render measured boxes separately from predictions; never add manual tracks."""
import argparse
import json
import subprocess
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
COLORS = {'INITIALIZED': (85, 175, 255), 'OBSERVED': (39, 222, 154),
          'REACQUIRED': (191, 130, 255), 'PREDICTED': (255, 191, 70),
          'TENTATIVE': (255, 191, 70), 'EXPIRED': (170, 178, 194),
          'NOT_INITIALIZED': (170, 178, 194)}
LABELS = {'INITIALIZED': '初始目標', 'OBSERVED': '偵測配對',
          'REACQUIRED': '重新配對', 'PREDICTED': '僅預測，尚未確認',
          'TENTATIVE': '候選待確認', 'EXPIRED': '已停止關聯／無可靠目標',
          'NOT_INITIALIZED': '等待 0.9 秒初始目標'}


def dashed(draw, box, fill, width=3, dash=12):
    x1,y1,x2,y2 = [int(v) for v in box]
    for x in range(x1, x2, dash*2):
        draw.line((x,y1,min(x+dash,x2),y1), fill=fill, width=width)
        draw.line((x,y2,min(x+dash,x2),y2), fill=fill, width=width)
    for y in range(y1, y2, dash*2):
        draw.line((x1,y,x1,min(y+dash,y2)), fill=fill, width=width)
        draw.line((x2,y,x2,min(y+dash,y2)), fill=fill, width=width)


def panel(bgr, record, title, trail=None, scale=1., target_label='OC12', seed_frame=9, fps=10.):
    h,w = bgr.shape[:2]
    header = 100
    im = Image.new('RGB',(w,h+header+40),(14,21,34))
    im.paste(Image.fromarray(cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)),(0,header))
    dr = ImageDraw.Draw(im)
    titlefont = ImageFont.truetype(FONT,25)
    font = ImageFont.truetype(FONT,20)
    small = ImageFont.truetype(FONT,16)
    color = COLORS[record['state']]
    dr.text((18,7), title, font=titlefont, fill=(240,246,255))
    dr.text((18,44),f"{record['time_s']:05.1f} 秒  |  {target_label}：{('等待初始目標' if record['state'] == 'NOT_INITIALIZED' else LABELS[record['state']])}",font=font,fill=color)
    conf=record['detection_confidence'];sim=record['appearance_similarity']
    suffix=''
    if conf is not None: suffix += f'偵測分數 {conf:.3f}'
    if sim is not None: suffix += f'    外觀相似度 {sim:.3f}'
    dr.text((660,48),suffix,font=small,fill=(197,211,230))
    dr.text((18,76),'框：實線＝配對，虛線＝預測｜軌跡保留全程；跨缺測連線僅示意',font=small,fill=(180,192,213))
    if trail:
        points=[(float(p[0]),float(p[1])+header) for p in trail]
        if len(points)>1: dr.line(points,fill=(28,215,154),width=3)
    box=record['bbox']
    if box is not None:
        x1,y1,x2,y2=box
        x1,x2=np.clip([x1,x2],0,w-1)
        y1,y2=np.clip([y1,y2],0,h-1)
        if x2>x1 and y2>y1:
            b=(x1,y1+header,x2,y2+header)
            if record['state'] in ['PREDICTED','TENTATIVE']:
                dashed(dr,b,color)
                lab=target_label+'?'
            else:
                dr.rectangle(b,outline=color,width=3)
                lab=target_label
            tw=dr.textbbox((0,0),lab,font=font)[2]+10
            ly=max(header,y1+header-29)
            dr.rectangle((x1,ly,min(x1+tw,w),ly+27),fill=(14,21,34))
            dr.text((x1+5,ly-2),lab,font=font,fill=color)
    dr.text((18,h+header+7),f'{target_label}｜僅第 {seed_frame} 幀（{seed_frame/fps:.1f} 秒）初始化；後續框由程式產生',font=small,fill=(185,198,219))
    if scale!=1:
        im=im.resize((round(im.width*scale)//2*2,round(im.height*scale)//2*2))
    return im


def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--video',required=True)
    pa.add_argument('--tracks',required=True)
    pa.add_argument('--out',required=True)
    pa.add_argument('--title',default='OC12｜YOLOv10n＋OSNet 外觀與運動關聯測試')
    pa.add_argument('--target-label', default='OC12')
    pa.add_argument('--seed-frame', type=int, default=9)
    pa.add_argument('--max-frame',type=int,default=100000)
    args=pa.parse_args()
    records=json.loads(Path(args.tracks).read_text())
    cap=cv2.VideoCapture(args.video)
    w,h=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps=cap.get(cv2.CAP_PROP_FPS)
    Path(args.out).parent.mkdir(parents=True,exist_ok=True)
    cmd=['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24',
         '-s',f'{w}x{h+140}','-r',str(fps),'-i','-','-an','-c:v','libx264',
         '-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-movflags','+faststart',args.out]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    trail=[]
    for i,r in enumerate(records):
        ok,bgr=cap.read()
        if not ok or i>args.max_frame:break
        if r['detection_index'] is not None:
            b=r['bbox'];trail.append(((b[0]+b[2])/2,(b[1]+b[3])/2))
        im=panel(bgr,r,args.title,trail,target_label=args.target_label,seed_frame=args.seed_frame,fps=fps)
        proc.stdin.write(np.asarray(im).tobytes())
        if i%100==0:print(f'rendered {i}/{len(records)}',flush=True)
    cap.release();proc.stdin.close()
    if proc.wait()!=0:raise RuntimeError('ffmpeg failed')
    print(args.out)


if __name__=='__main__':main()
