"""Render observations only; never draw an unseen box as a measurement."""
from collections import defaultdict
import json
import subprocess
import cv2
import numpy as np


def draw_id_label(image, vehicle_id, x, y, *, occupied=None):
    """Fixed display convention: white ID text, red background, white border."""
    text=f'ID {vehicle_id}'
    font,scale,thickness=cv2.FONT_HERSHEY_SIMPLEX,.55,2
    padding=2*thickness
    (text_width,text_height),baseline=cv2.getTextSize(text,font,scale,thickness)
    width=text_width+2*padding
    height=text_height+baseline+2*padding
    left=max(0,min(round(x),image.shape[1]-width-1))
    top=max(0,min(round(y)-height,image.shape[0]-height-1))
    if occupied is not None:
        def slots():
            levels={top}
            levels.update(y1-height-padding for _,y1,_,_ in occupied if y1-height-padding<top)
            for y_top in sorted(levels,reverse=True):
                if y_top<0:
                    break
                for x_left in (left,left-width):
                    if x_left>=0:
                        yield x_left,y_top
        for u,v in slots():
            if all(u+width+padding<=x1 or x2+padding<=u or v+height+padding<=y1 or y2+padding<=v
                   for x1,y1,x2,y2 in occupied):
                left,top=u,v
                break
        occupied.append((left,top,left+width,top+height))
    cv2.rectangle(image,(left,top),(left+width,top+height),(0,0,255),-1)
    cv2.rectangle(image,(left,top),(left+width,top+height),(255,255,255),thickness)
    cv2.putText(image,text,(left+padding,top+padding+text_height),
                font,scale,(255,255,255),thickness,cv2.LINE_AA)


def render(video, out, db, count, fps, width, height, polygon, passes=None):
    passes = passes or out/'passes.json'
    report = json.loads(passes.read_text()) if passes.exists() else {}
    locked = set(map(int,report['locked'])) if report else None
    removed = {i for rows in report.get('removed_short',{}).values() for i in rows}
    removed.update(i for r in report.get('rounds',[]) for change in r['changes']
                   for i in change.get('duplicates',[]))
    intermediate=out/'preview-mp4v.mp4'
    cap=cv2.VideoCapture(str(video))
    writer=cv2.VideoWriter(str(intermediate),cv2.VideoWriter_fourcc(*'mp4v'),fps,(width,height))
    trails=defaultdict(list)
    try:
        if not cap.isOpened() or not writer.isOpened():
            raise RuntimeError('Cannot open preview reader/writer')
        for frame in range(count):
            ok,image=cap.read()
            if not ok:
                raise RuntimeError(f'Preview decode failed at {frame}')
            cv2.polylines(image,[polygon],True,(0,220,255),2)
            rows=db.execute('''SELECT o.id,o.vehicle_id,d.x1,d.y1,d.x2,d.y2 FROM observation o
                JOIN detection d ON d.frame=o.frame AND d.det_index=o.det_index WHERE o.frame=?''',(frame,))
            labels=[]
            for idx,vid,x1,y1,x2,y2 in rows:
                if idx in removed:
                    continue
                color=(0,200,0) if vid is not None and (locked is None or vid in locked) else (0,160,255)
                cv2.rectangle(image,(round(x1),round(y1)),(round(x2),round(y2)),color,2)
                if vid is not None:
                    labels.append((vid,x1,y1))
                else:
                    cv2.putText(image,'unassigned',(round(x1),max(16,round(y1)-5)),cv2.FONT_HERSHEY_SIMPLEX,.55,color,2)
                point=(round((x1+x2)/2),round(y2))
                if vid is not None:
                    if trails[vid] and trails[vid][-1][0]!=frame-1:
                        trails[vid]=[]
                    trails[vid].append((frame,point))
                    cv2.polylines(image,[np.array([p for _,p in trails[vid]],np.int32)],False,color,2)
                cv2.circle(image,point,3,color,-1)
            occupied=[]
            for vid,x,y in sorted(labels,key=lambda label:(-label[1],label[0])):
                draw_id_label(image,vid,x,y,occupied=occupied)
            cv2.putText(image,f'{frame/fps:.2f}s | frame {frame} | observed only',(20,30),
                        cv2.FONT_HERSHEY_SIMPLEX,.7,(255,255,255),2)
            if locked is not None:
                cv2.putText(image,'Green: locked   Orange: review',(20,60),
                            cv2.FONT_HERSHEY_SIMPLEX,.7,(255,255,255),2)
            writer.write(image)
            if frame in {0,count//2,count-1}:
                cv2.imwrite(str(out/f'review-{frame:06d}.jpg'),image)
    finally:
        cap.release()
        writer.release()
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-n','-i',str(intermediate),
                    '-an','-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart',str(out/'preview.mp4')],check=True)
