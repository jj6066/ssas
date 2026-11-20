"""Review evidence, never use reference timestamps to select a result."""
import argparse,json,html
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--results',type=Path,required=True);a=p.parse_args()
d=json.loads(a.results.read_text());rows=d['rows'];real=[r for r in rows if not r.get('excluded') and not r.get('synthetic_occlusion')];masked=[r for r in rows if r.get('synthetic_occlusion')]
summary={'held_out_images':len(real),'excluded_training_images':sum(bool(r.get('excluded')) for r in rows),'template_complete':sum(bool(r['template_values']) for r in real),'ocr_any_complete':sum(bool(r['ocr_values']) for r in real),'ocr_ambiguous':sum(len(r['ocr_values'])>1 for r in real),'synthetic_occlusions':len(masked),'synthetic_occlusion_false_complete_ocr':sum(bool(r['ocr_values']) for r in masked),'synthetic_occlusion_false_complete_template':sum(bool(r['template_values']) for r in masked),'endpoints':[]}
for source in dict.fromkeys(r['source'] for r in real):
 for end in ['start','end']:
  candidates=[r for r in real if r['source']==source and r['end']==end and len(r['ocr_values'])==1]
  chronological=sorted(candidates,key=lambda r:r['frame'])
  monotonic=all(left['ocr_values'][0]<=right['ocr_values'][0] for left,right in zip(chronological,chronological[1:]))
  selected=min(candidates,key=lambda r:r['offset_seconds']) if candidates and monotonic else None
  summary['endpoints'].append({'source':source,'end':end,'supporting_frames':len(candidates),'monotonic':monotonic,'candidate':selected['ocr_values'][0] if selected else None,'frame':selected['frame'] if selected else None,'image':selected['image'] if selected else None,'status':'needs_visual_confirmation' if selected else 'unresolved'})
parts=['<!doctype html><meta charset="utf-8"><title>OpenCV 模板與多幀 OCR 實驗</title><style>body{font:16px sans-serif;max-width:1200px;margin:auto;padding:20px}img{max-width:100%}pre{white-space:pre-wrap}td,th{border:1px solid #bbb;padding:8px}table{border-collapse:collapse}details{margin:15px 0}</style><h1>OpenCV 模板與首尾多幀實驗</h1><p>未改正式系統。單字模板取自已確認訓練圖，該兩張原圖排除評分；相鄰幀並非獨立資料集。定位仍使用 PP-OCRv5 detector，模板辨字使用 cv2.matchTemplate；另一支為 OpenCV 前處理＋PP-OCRv5 English Mobile。沒有以已知時間篩選輸出。</p><pre>'+html.escape(json.dumps(summary,ensure_ascii=False,indent=2))+'</pre>']
for endpoint in summary['endpoints']:
 parts.append('<h2>'+html.escape(endpoint['source']+' '+endpoint['end'])+'</h2>')
 if endpoint['image']:parts.append(f'<p>候選（待確認）：{endpoint["candidate"]}，影格 {endpoint["frame"]}</p><img src="{endpoint["image"]}">')
for r in real+masked:
 parts.append('<details><summary>'+html.escape(f'{r["source"]} {r["end"]} frame {r["frame"]} '+('人工遮擋' if r.get('synthetic_occlusion') else '原影格'))+'</summary>')
 parts.append(f'<img src="{r["image"]}"><pre>'+html.escape(json.dumps(r,ensure_ascii=False,indent=2))+'</pre></details>')
(a.results.parent/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
(a.results.parent/'review.html').write_text('\n'.join(parts))
print(json.dumps(summary,ensure_ascii=False,indent=2))
