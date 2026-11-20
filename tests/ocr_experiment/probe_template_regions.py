import argparse,json
from pathlib import Path
import cv2
from rapidocr import RapidOCR
from rapidocr.utils.typings import OCRVersion,ModelType
p=argparse.ArgumentParser();p.add_argument('--images',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--models',required=True);a=p.parse_args()
a.out.mkdir(parents=True,exist_ok=True)
r=RapidOCR(params={'Global.model_root_dir':a.models,'Det.ocr_version':OCRVersion.PPOCRV5,'Det.model_type':ModelType.MOBILE,'Rec.ocr_version':OCRVersion.PPOCRV5,'Rec.model_type':ModelType.MOBILE,'Rec.lang_type':'en','EngineConfig.onnxruntime.intra_op_num_threads':2,'EngineConfig.onnxruntime.inter_op_num_threads':2})
rows=[]
for path in sorted(a.images.glob('*.png')):
 im=cv2.imread(str(path));o=r(im)
 entries=[]
 for i,(box,text) in enumerate(zip(o.boxes,o.txts)):
  if sum(c.isdigit() for c in text)<8:continue
  x,y,w,h=cv2.boundingRect(box.astype('int32'));crop=im[max(0,y):y+h,max(0,x):x+w];cv2.imwrite(str(a.out/f'{path.stem}_{i}.png'),crop)
  edges=cv2.Canny(cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY),80,160)
  contours,_=cv2.findContours(edges,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
  boxes=sorted([cv2.boundingRect(c) for c in contours if cv2.boundingRect(c)[3]>=h*.35])
  entries.append({'text':text,'box':[x,y,w,h],'components':boxes})
 rows.append({'image':str(path),'entries':entries})
print(json.dumps(rows),flush=True);(a.out/'regions.json').write_text(json.dumps(rows,indent=2))
