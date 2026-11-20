"""Test-only: first readable frame starts one consecutive five-frame block."""
import argparse,json,math,time
from pathlib import Path
import cv2,numpy as np
from rapidocr import RapidOCR
from rapidocr.utils.typings import OCRVersion,ModelType
from template_trial import analyze


def validate_block(rows,direction,required_count):
 if len(rows)!=required_count:return False,'incomplete_block'
 if any(len(r['ocr_values'])!=1 for r in rows):return False,'unreadable_or_ambiguous_frame'
 for a,b in zip(rows,rows[1:]):
  if b['frame']!=a['frame']+direction:return False,'nonconsecutive_frames'
  if (direction==1 and b['ocr_values'][0]<a['ocr_values'][0]) or (direction==-1 and b['ocr_values'][0]>a['ocr_values'][0]):return False,'clock_order_conflict'
 return True,None


def main():
 p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--sources',type=Path,required=True);p.add_argument('--models',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--consecutive-frames',type=int,required=True);a=p.parse_args()
 if a.consecutive_frames<1:p.error('consecutive-frames must be positive')
 cfg=json.loads(a.config.read_text());sources=json.loads(a.sources.read_text());a.out.mkdir(parents=True,exist_ok=True)
 cv2.setNumThreads(cfg['threads'])
 reader=RapidOCR(params={'Global.model_root_dir':a.models,'Det.ocr_version':OCRVersion.PPOCRV5,'Det.model_type':ModelType.MOBILE,'Rec.ocr_version':OCRVersion.PPOCRV5,'Rec.model_type':ModelType.MOBILE,'Rec.lang_type':'en','EngineConfig.onnxruntime.intra_op_num_threads':cfg['threads'],'EngineConfig.onnxruntime.inter_op_num_threads':cfg['threads']})
 all_results=[]
 for source in sources:
  cap=cv2.VideoCapture(source['path']);count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT));fps=cap.get(cv2.CAP_PROP_FPS)
  cap.set(cv2.CAP_PROP_POS_FRAMES,0);ok,first=cap.read();assert ok
  detected=reader(first,use_det=True,use_cls=True,use_rec=True)
  seeds=[]
  if detected.boxes is not None:
   seeds=[b for b in detected.boxes if cv2.boundingRect(b.astype(np.int32))[2]/max(1,cv2.boundingRect(b.astype(np.int32))[3])>=cfg['minimum_text_aspect']]
  endpoints=[]
  for end,direction in [('start',1),('end',-1)]:
   scan=[];block=[];begun=time.perf_counter();found=False
   search_limit=min(count,max(1,math.ceil(fps*cfg['endpoint_window_seconds'])))
   for offset in range(min(count,search_limit+a.consecutive_frames-1)):
    if not found and offset>=search_limit:break
    frame=offset if direction==1 else count-1-offset
    cap.set(cv2.CAP_PROP_POS_FRAMES,frame);ok,im=cap.read()
    if not ok:
     row={'frame':frame,'ocr_values':[],'decode_error':True}
    else:
     name=f'{Path(source["name"]).stem}_{end}_{frame}';cv2.imwrite(str(a.out/f'{name}.png'),im)
     result=analyze(im,reader,[],cfg,a.out,name,seeds)
     row={'frame':frame,'image':f'{name}.png',**result}
    scan.append(row)
    if not found and len(row['ocr_values'])==1:found=True
    if found:block.append(row)
    if len(block)==a.consecutive_frames:break
   accepted,reason=validate_block(block,direction,a.consecutive_frames)
   endpoint={'end':end,'status':'success' if accepted else 'ocr_failed','reason':reason if found else 'no_readable_frame_in_search_window','timestamp':block[0]['ocr_values'][0] if accepted else None,'first_readable_frame':block[0]['frame'] if block else None,'seconds':time.perf_counter()-begun,'block':block,'search':scan}
   endpoints.append(endpoint)
   print(json.dumps({'source':source['name'],**{k:v for k,v in endpoint.items() if k not in ['block','search']},'block_values':[(r['frame'],r['ocr_values']) for r in block]},ensure_ascii=False),flush=True)
  cap.release()
  all_results.append({'source':source['name'],'status':'success' if all(e['status']=='success' for e in endpoints) else 'ocr_failed','endpoints':endpoints})
  (a.out/'results.json').write_text(json.dumps({'policy':{'consecutive_frames':a.consecutive_frames,'includes_first_readable':True,'search_window_seconds':cfg['endpoint_window_seconds'],'restart_block_on_failure':False,'both_endpoints_required':True,'constant_rate_required':False},'results':all_results},ensure_ascii=False,indent=2)+'\n')
 print(json.dumps([(r['source'],r['status']) for r in all_results]),flush=True)

if __name__=='__main__':main()
