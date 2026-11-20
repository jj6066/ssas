"""Standalone OpenCV template matching and preprocessing trial; no backend writes."""
import argparse,hashlib,json,time
from datetime import datetime
from pathlib import Path
import cv2,numpy as np
from rapidocr import RapidOCR
from rapidocr.utils.typings import OCRVersion,ModelType
from run import dates


def parsed(texts):
 import re
 return dates([re.sub(r'(\d{4}\s*[-/.]\s*\d{2}\s*[-/.]\s*\d{2})(?=\d{2}\s*:)',r'\1 ',t) for t in texts])


def template_read(crop,bank,cfg):
 gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
 hits=[]
 for item,template in bank:
  for ratio in cfg.get('template_height_ratios',[1]):
   target_h=max(2,round(gray.shape[0]*ratio));target_w=max(1,round(template.shape[1]*target_h/template.shape[0]))
   if target_w>gray.shape[1] or target_h>gray.shape[0]:continue
   t=cv2.resize(template,(target_w,target_h))
   if cfg.get('template_representation','edges')=='gray':
    te,ge=t,gray
   else:
    te=cv2.Canny(t,cfg['canny_low'],cfg['canny_high'])
    ge=cv2.Canny(gray,cfg['canny_low'],cfg['canny_high'])
   if not np.any(te):continue
   result=cv2.matchTemplate(ge,te,cv2.TM_CCOEFF_NORMED).max(axis=0)
   peaks=np.where((result>=cfg['match_threshold']) & (result>=np.r_[-1,result[:-1]]) & (result>=np.r_[result[1:],-1]))[0]
   for x in peaks:
    hits.append({'digit':item['digit'],'x':int(x),'w':target_w,'score':float(result[x]),'scale':ratio})
 chosen=[]
 for hit in sorted(hits,key=lambda x:-x['score']):
  overlap=lambda other:max(0,min(hit['x']+hit['w'],other['x']+other['w'])-max(hit['x'],other['x']))/min(hit['w'],other['w'])
  if any(overlap(o)>cfg['nms_overlap'] for o in chosen):continue
  alternatives=[o['score'] for o in hits if o['digit']!=hit['digit'] and overlap(o)>cfg['nms_overlap']]
  hit['margin']=hit['score']-max(alternatives,default=0)
  chosen.append(hit)
 chosen.sort(key=lambda x:x['x'])
 digits=''.join(x['digit'] for x in chosen)
 value=None
 if len(digits)==14 and all(x['margin']>=cfg['match_margin'] for x in chosen):
  try:value=datetime.strptime(digits,'%Y%m%d%H%M%S').isoformat(sep=' ')
  except ValueError:pass
 return {'digits':digits,'timestamp':value,'matches':chosen}


def analyze(im,r,bank,cfg,out,prefix,seed_boxes=()):
 output=r(im,use_det=True,use_cls=True,use_rec=True);bands=[]
 proposals=list(output.boxes) if output.boxes is not None else []
 for seed in seed_boxes:
  if not any(np.max(np.abs(seed-box)) < 5 for box in proposals):proposals.append(seed)
 for idx,box in enumerate(proposals):
  x,y,w,h=cv2.boundingRect(box.astype(np.int32));x=max(x,0);y=max(y,0)
  if w/max(h,1)<cfg['minimum_text_aspect']:continue
  crop=im[y:y+h,x:x+w]
  if not crop.size:continue
  cv2.imwrite(str(out/f'{prefix}_band{idx}.png'),crop)
  base=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
  variants={'original':crop,'gray':base,'otsu':cv2.threshold(base,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]}
  if cfg.get('color_opponents'):
   channels=cv2.split(crop)
   for channel in range(len(channels)):
    other=[v for i,v in enumerate(channels) if i!=channel]
    contrast=cv2.subtract(cv2.min(*other),channels[channel])
    if not np.any(contrast):continue
    contrast=cv2.normalize(contrast,None,0,255,cv2.NORM_MINMAX)
    mask=cv2.threshold(contrast,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]
    projection=np.sum(mask>0,axis=1)
    active=np.where(projection>=projection.max()*cfg['projection_row_fraction'])[0]
    if len(active):
     variants[f'opponent_{channel}']=255-contrast[active[0]:active[-1]+1]
  texts={};values=set()
  for name,v in variants.items():
   v=cv2.resize(v,None,fx=cfg['scale'],fy=cfg['scale'],interpolation=cv2.INTER_CUBIC)
   if v.ndim==2:v=cv2.cvtColor(v,cv2.COLOR_GRAY2BGR)
   o=r(v,use_det=False,use_cls=False)
   texts[name]=list(o.txts or []);values.update(parsed(texts[name]))
  t=template_read(crop,bank,cfg)
  bands.append({'box':[x,y,w,h],'texts':texts,'ocr_values':sorted(values),'template':t})
 return {'bands':bands,'ocr_values':sorted(set(v for b in bands for v in b['ocr_values'])),
         'template_values':sorted(set(b['template']['timestamp'] for b in bands if b['template']['timestamp']))}


def main():
 p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--sources',type=Path,required=True);p.add_argument('--bank',type=Path,required=True);p.add_argument('--models',required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
 cfg=json.loads(a.config.read_text());sources=json.loads(a.sources.read_text());data=json.loads(a.bank.read_text());a.out.mkdir(parents=True,exist_ok=True)
 cv2.setNumThreads(cfg['threads'])
 bank=[(x,cv2.imread(str(a.bank.parent/x['path']),cv2.IMREAD_GRAYSCALE)) for x in data['templates']]
 train_hashes={x['sha256'] for x in data['sources'] if x['accepted']}
 r=RapidOCR(params={'Global.model_root_dir':a.models,'Det.ocr_version':OCRVersion.PPOCRV5,'Det.model_type':ModelType.MOBILE,'Rec.ocr_version':OCRVersion.PPOCRV5,'Rec.model_type':ModelType.MOBILE,'Rec.lang_type':'en','EngineConfig.onnxruntime.intra_op_num_threads':cfg['threads'],'EngineConfig.onnxruntime.inter_op_num_threads':cfg['threads']})
 rows=[]
 for source in sources:
  cap=cv2.VideoCapture(source['path']);n=int(cap.get(cv2.CAP_PROP_FRAME_COUNT));fps=cap.get(cv2.CAP_PROP_FPS)
  offsets=sorted(set(int(x) for x in np.linspace(0,min(n//2-1,round(fps*cfg['endpoint_window_seconds'])),cfg['samples_per_endpoint'])))
  cap.set(cv2.CAP_PROP_POS_FRAMES,0);ok,seed=cap.read();assert ok
  first=r(seed,use_det=True,use_cls=True,use_rec=True)
  seed_boxes=[]
  if cfg.get('reuse_first_frame_regions') and first.boxes is not None:
   seed_boxes=[b for b in first.boxes if cv2.boundingRect(b.astype(np.int32))[2]/max(1,cv2.boundingRect(b.astype(np.int32))[3])>=cfg['minimum_text_aspect']]
  for end in ['start','end']:
   for offset in offsets:
    frame=offset if end=='start' else n-1-offset
    cap.set(cv2.CAP_PROP_POS_FRAMES,frame);ok,im=cap.read();assert ok
    prefix=f'{Path(source["name"]).stem}_{end}_{frame}';path=a.out/f'{prefix}.png';cv2.imwrite(str(path),im)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    if digest in train_hashes:
     rows.append({'source':source['name'],'end':end,'frame':frame,'excluded':'template_training_image'});continue
    begun=time.perf_counter();result=analyze(im,r,bank,cfg,a.out,prefix,seed_boxes)
    row={'source':source['name'],'end':end,'frame':frame,'fps':fps,'offset_seconds':offset/fps,'image':path.name,'sha256':digest,'seconds':time.perf_counter()-begun,**result};rows.append(row)
    print(json.dumps({k:v for k,v in row.items() if k not in ['bands','sha256','image']}),flush=True)
    # Controlled occlusion: mask a central portion of the automatically detected band.
    # This is a synthetic stress test, not evidence of actual natural occlusion.
    if offset==offsets[1] and result['bands']:
     occluded=im.copy();box=max(result['bands'],key=lambda b:b['box'][2])['box'];x,y,w,h=box
     left=x+(w-round(w*cfg['mask_width_fraction']))//2
     cv2.rectangle(occluded,(left,y),(left+round(w*cfg['mask_width_fraction']),y+h),(0,0,0),-1)
     maskpath=a.out/f'{prefix}_synthetic_occlusion.png';cv2.imwrite(str(maskpath),occluded)
     stress=analyze(occluded,r,bank,cfg,a.out,prefix+'_masked',seed_boxes)
     rows.append({'source':source['name'],'end':end,'frame':frame,'synthetic_occlusion':True,'image':maskpath.name,**stress})
    (a.out/'results.json').write_text(json.dumps({'config':cfg,'covered_digits':data['covered_digits'],'rows':rows},ensure_ascii=False,indent=2))
  cap.release()
 print('Complete',len(rows),'observations',flush=True)

if __name__=='__main__':main()
