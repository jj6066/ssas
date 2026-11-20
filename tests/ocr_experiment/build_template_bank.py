"""Learn individual glyph crops only from separately confirmed training images."""
import argparse,json,hashlib
from pathlib import Path
import cv2,numpy as np
from rapidocr import RapidOCR
from run import dates
p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--labels',type=Path,required=True);p.add_argument('--models',required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
cfg=json.loads(a.config.read_text());labels=json.loads(a.labels.read_text());a.out.mkdir(parents=True,exist_ok=True)
r=RapidOCR(params={'Global.model_root_dir':a.models,'EngineConfig.onnxruntime.intra_op_num_threads':cfg['threads'],'EngineConfig.onnxruntime.inter_op_num_threads':cfg['threads']})
bank=[];sources=[]
for rel in cfg['training_images']:
 path=a.config.parent/rel;im=cv2.imread(str(path));o=r(im,return_word_box=True,return_single_char_box=True)
 source={'image':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'accepted':False}
 for text,words in zip(o.txts,o.word_results):
  # Never silently train on an OCR error; this is compared to user-confirmed training label.
  if dates([text]) != [labels[path.name]]:continue
  source['accepted']=True
  for char,score,box in words:
   if len(char)!=1 or not char.isdigit():continue
   x,y,w,h=cv2.boundingRect(np.asarray(box,dtype=np.int32));x=max(x,0);y=max(y,0)
   crop=im[y:y+h,x:x+w]
   if not crop.size:continue
   name=f'{path.stem}_{len(bank):03d}_{char}.png';cv2.imwrite(str(a.out/name),crop)
   bank.append({'digit':char,'path':name,'source':str(path),'box':[x,y,w,h],'ocr_score':float(score)})
 sources.append(source)
(a.out/'bank.json').write_text(json.dumps({'sources':sources,'templates':bank,'covered_digits':sorted(set(x['digit'] for x in bank))},indent=2))
print(json.dumps({'sources':sources,'templates':len(bank),'covered_digits':sorted(set(x['digit'] for x in bank))}),flush=True)
# Contact sheet is QA only; never used by recognition.
canvas=np.full((max(1,(len(bank)+9)//10)*100,800,3),255,np.uint8)
for i,item in enumerate(bank):
 im=cv2.imread(str(a.out/item['path']));im=cv2.resize(im,(60,60));x=(i%10)*80;y=(i//10)*100;canvas[y:y+60,x:x+60]=im;cv2.putText(canvas,item['digit'],(x+20,y+85),cv2.FONT_HERSHEY_SIMPLEX,.7,(0,0,0),1)
cv2.imwrite(str(a.out/'contact_sheet.png'),canvas)
