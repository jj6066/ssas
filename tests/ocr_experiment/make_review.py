"""Render original OCR outputs; separately score whitespace-normalized dates."""
import html,json,re
from pathlib import Path
from run import dates
root=Path(__file__).resolve().parent
labels=json.loads((root/'labels.json').read_text())
files=['current','rapidocr','easyocr','ppocrv5_en_mobile','current_minsheng','rapidocr_minsheng','easyocr_minsheng','ppocrv5_en_mobile_minsheng']
parts=['<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>OCR 人工核對</title><style>body{font:16px sans-serif;max-width:1250px;margin:30px auto;padding:15px}img{width:100%}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:10px;text-align:left}pre{white-space:pre-wrap}section{margin-bottom:50px}</style><h1>四套 OCR 原始結果</h1><p>原五張答案已由使用者確認。Minsheng 首尾待確認，不納入成功率。日期和時間之間缺空格另做格式正規化，不替換、補猜任何數字；原始結果不覆蓋。</p>']
reports={};summary={}
for name in files:
 p=root/'results'/f'{name}.json'
 if not p.exists():continue
 d=json.loads(p.read_text());reports[name]=d
 normalized=[]
 for r in d['results']:
  texts=[re.sub(r'(\d{4}\s*[-/.]\s*\d{2}\s*[-/.]\s*\d{2})(?=\d{2}\s*:)',r'\1 ',t) for t in r['texts']]
  values=dates(texts)
  normalized.append({'image':r['image'],'timestamps':values,'correct':values==[labels[r['image']]] if r['image'] in labels else None})
 summary[name]={'scored_samples':sum(r['correct'] is not None for r in normalized),'correct':sum(r['correct'] is True for r in normalized),'results':normalized}
for folder in ['fixtures','minsheng_fixtures']:
 for path in sorted((root/folder).glob('*.png')):
  parts.append(f'<section><h2>{path.name}</h2><img src="{folder}/{path.name}"><p>使用者已確認答案：{labels.get(path.name,"待確認")}</p><table><tr><th>模型設定</th><th>原始文字</th><th>格式正規化後</th><th>秒</th></tr>')
  for name,d in reports.items():
   for r in d['results']:
    if r['image']!=path.name:continue
    n=next(v for v in summary[name]['results'] if v['image']==path.name)
    parts.append(f'<tr><td>{name}</td><td><pre>{html.escape(chr(10).join(r["texts"]))}</pre></td><td>{html.escape(str(n["timestamps"]))}</td><td>{r["seconds"]}</td></tr>')
  parts.append('</table></section>')
parts.append('</html>')
(root/'review.html').write_text('\n'.join(parts))
(root/'results'/'whitespace_normalized_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
