"""Offline full-frame OCR experiment. Labels are loaded only AFTER inference."""
import argparse
from datetime import datetime
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import shutil
import sys
import time


def dates(texts):
    # Formatting normalization only: no guessed/replaced digits.
    text = ' '.join(texts).translate(str.maketrans({'：': ':', '－': '-', '–': '-', '—': '-'}))
    pattern = r'(?<!\d)(\d{4})\s*[-/.]\s*(\d{2})\s*[-/.]\s*(\d{2})\s+(\d{2})\s*:\s*(\d{2})\s*:\s*(\d{2})(?!\d)'
    found = set()
    for match in re.finditer(pattern, text):
        try:
            found.add(datetime(*map(int, match.groups())).isoformat(sep=' '))
        except ValueError:
            pass
    return sorted(found)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--engine', choices=['current', 'rapidocr', 'easyocr'], required=True)
    p.add_argument('--images', type=Path, required=True)
    p.add_argument('--labels', type=Path)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--model-dir', type=Path, required=True)
    p.add_argument('--threads', type=int, required=True)
    p.add_argument('--timezone', required=True)
    p.add_argument('--rapid-config', type=Path)
    p.add_argument('--labels-confirmed', action='store_true')
    a = p.parse_args()
    import cv2
    cv2.setNumThreads(a.threads)
    a.model_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    versions = {}
    if a.engine == 'current':
        root = Path(__file__).resolve().parents[2]
        sys.path[:0] = [str(root), str(root/'backend')]
        from workers.video_intake_worker import read_clock, UnreliableClock
        def infer(path):
            try:
                value = read_clock(path,a.timezone,shutil.which('tesseract'))
                return [value.replace(tzinfo=None).isoformat(sep=' ')], []
            except UnreliableClock:
                return [], []
    elif a.engine == 'rapidocr':
        from rapidocr import RapidOCR
        params = json.loads(a.rapid_config.read_text()) if a.rapid_config else {}
        params.update({'Global.model_root_dir': str(a.model_dir),
                       'EngineConfig.onnxruntime.intra_op_num_threads': a.threads,
                       'EngineConfig.onnxruntime.inter_op_num_threads': a.threads})
        versions['model_config'] = dict(params)
        from rapidocr.utils.typings import OCRVersion, ModelType, EngineType, TaskType
        enum_types = {'ocr_version':OCRVersion,'model_type':ModelType,
                      'engine_type':EngineType,'task_type':TaskType}
        params = {k:enum_types[k.rsplit('.',1)[-1]](v)
                  if k.rsplit('.',1)[-1] in enum_types else v for k,v in params.items()}
        reader = RapidOCR(params=params)
        versions['rapidocr'] = importlib.metadata.version('rapidocr')
        versions['onnxruntime'] = importlib.metadata.version('onnxruntime')
        def infer(path):
            result = reader(str(path))
            return list(result.txts or []), [] if result.scores is None else [float(x) for x in result.scores]
    else:
        import torch
        torch.set_num_threads(a.threads)
        import easyocr
        reader = easyocr.Reader(['en'],gpu=False,model_storage_directory=str(a.model_dir),verbose=False)
        versions['easyocr'] = importlib.metadata.version('easyocr')
        def infer(path):
            result = reader.readtext(str(path),detail=1)
            return [r[1] for r in result], [float(r[2]) for r in result]
    loaded = time.perf_counter()-started
    rows = []
    for path in sorted(a.images.glob('*.png')):
        started = time.perf_counter()
        try:
            texts,scores = infer(path)
            row = {'image':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                   'texts':texts,'scores':scores,'timestamps':dates(texts)}
        except Exception as exc:
            row = {'image':path.name,'error':f'{type(exc).__name__}: {exc}','timestamps':[]}
        row['seconds'] = round(time.perf_counter()-started,3)
        rows.append(row)
        print(json.dumps(row,ensure_ascii=False),flush=True)
    # Ground truth cannot affect inference, region selection, or parsing.
    labels = json.loads(a.labels.read_text()) if a.labels else {}
    for row in rows:
        if row['image'] not in labels:
            row.update(expected=None, correct=None, false_timestamp=None)
            continue
        expected = labels[row['image']]
        row['expected'] = expected
        row['correct'] = row['timestamps'] == ([] if expected is None else [expected]) and 'error' not in row
        row['false_timestamp'] = bool(row['timestamps']) and not row['correct']
    result = {'label_status':'user_confirmed' if a.labels_confirmed else 'pending_user_confirmation','engine':a.engine,'versions':versions,'device':'cpu','threads':a.threads,
              'initialization_seconds':round(loaded,3),'samples':len(rows),'scored_samples':sum(r['correct'] is not None for r in rows),
              'correct':sum(r['correct'] is True for r in rows),
              'false_timestamp':sum(r['false_timestamp'] is True for r in rows),
              'mean_inference_seconds':sum(r['seconds'] for r in rows)/len(rows),'results':rows}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='results'}),flush=True)

if __name__ == '__main__':
    main()
