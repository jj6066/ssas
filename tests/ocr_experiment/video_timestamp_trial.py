"""Read-only video endpoint OCR trial; all source/ROI/sampling choices are CLI inputs."""
import argparse
from datetime import datetime
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import shutil
import time

import cv2

CLOCK = re.compile(r'(?<!\d)(\d{4})\s*[-/.]\s*(\d{2})\s*[-/.]\s*(\d{2})\s+(\d{2})\s*:\s*(\d{2})\s*:\s*(\d{2})(?!\d)')


def timestamps(text):
    result = set()
    for match in CLOCK.finditer(text):
        try:
            result.add(datetime(*map(int, match.groups())).isoformat(sep=' '))
        except ValueError:
            pass
    return sorted(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--roi', nargs=4, type=float, required=True, metavar=('X', 'Y', 'WIDTH', 'HEIGHT'))
    parser.add_argument('--attempt-frames', type=int, required=True)
    parser.add_argument('--psm', nargs='+', type=int, required=True)
    parser.add_argument('--scale', type=float, required=True)
    parser.add_argument('--tessdata-dir', type=Path)
    parser.add_argument('--timezone', required=True)
    parser.add_argument('--production', action='store_true', help='Call deployed worker read_clock on full frames; ROI only affects review crops')
    args = parser.parse_args()
    x,y,w,h = args.roi
    if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0 and x+w <= 1 and y+h <= 1):
        parser.error('ROI must be normalized and inside the image')
    if args.attempt_frames < 1 or args.scale <= 0:
        parser.error('frame attempts and scale must be positive')
    videos = sorted(args.input_dir.glob('*.mp4'))
    if not videos:
        parser.error('no mp4 files')
    args.output_dir.mkdir(parents=True, exist_ok=False)
    if args.production:
        root = Path(__file__).resolve().parents[2]
        sys.path[:0] = [str(root), str(root/'backend')]
        from workers.video_intake_worker import read_clock, UnreliableClock
    rows = []
    started = time.monotonic()
    for index, path in enumerate(videos, 1):
        cap = cv2.VideoCapture(str(path))
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        row = {'video': str(path), 'frame_count_metadata': count, 'fps': fps, 'endpoints': {}}
        for side in ('start', 'end'):
            attempts = []
            chosen = None
            for offset in range(min(args.attempt_frames, count)):
                frame = offset if side == 'start' else count-1-offset
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
                ok, image = cap.read()
                if not ok:
                    attempts.append({'frame': frame, 'error': 'decode_failed'})
                    continue
                height,width = image.shape[:2]
                crop = image[int(y*height):int((y+h)*height), int(x*width):int((x+w)*width)]
                stem = f'{index:02d}_{side}_{frame}'
                crop_path = args.output_dir / f'{stem}_crop.png'
                cv2.imwrite(str(crop_path), crop)
                gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                # Invert for conventional dark glyphs on a light background.
                prepared = cv2.resize(255-gray, None, fx=args.scale, fy=args.scale, interpolation=cv2.INTER_CUBIC)
                prepared_path = args.output_dir / f'{stem}_ocr.png'
                cv2.imwrite(str(prepared_path), prepared)
                readings = []
                if args.production:
                    full_path = args.output_dir / f'{stem}_full.png'
                    cv2.imwrite(str(full_path), image)
                    try:
                        value = read_clock(full_path, args.timezone, shutil.which('tesseract'))
                        readings.append({'pipeline':'production', 'text':value.isoformat(),
                                         'timestamps':[value.replace(tzinfo=None).isoformat(sep=' ')]})
                    except UnreliableClock as exc:
                        readings.append({'pipeline':'production', 'error':str(exc), 'timestamps':[]})
                for mode in ([] if args.production else args.psm):
                    command = ['tesseract', str(prepared_path), 'stdout', '-l', 'eng', '--psm', str(mode)]
                    if args.tessdata_dir:
                        command += ['--tessdata-dir', str(args.tessdata_dir)]
                    process = subprocess.run(command, capture_output=True, text=True, timeout=30)
                    readings.append({'psm': mode, 'text': process.stdout, 'stderr': process.stderr,
                                     'returncode': process.returncode,
                                     'timestamps': timestamps(process.stdout) if process.returncode == 0 else []})
                values = sorted({v for r in readings for v in r['timestamps']})
                attempt = {'frame': frame, 'crop': crop_path.name, 'prepared': prepared_path.name,
                           'decoded_frame_sha256': hashlib.sha256(image.tobytes()).hexdigest(),
                           'readings': readings, 'candidates': values}
                attempts.append(attempt)
                if len(values) == 1:
                    chosen = {'timestamp': values[0], 'frame': frame, 'crop': crop_path.name}
                    break
                if len(values) > 1:
                    # Never choose a preferred answer from conflicting readings.
                    break
            row['endpoints'][side] = {'selected': chosen, 'attempts': attempts}
        cap.release()
        first = row['endpoints']['start']['selected']
        last = row['endpoints']['end']['selected']
        elapsed = (datetime.fromisoformat(last['timestamp'])-datetime.fromisoformat(first['timestamp'])).total_seconds() if first and last else None
        row['recognized_ordered_pair'] = elapsed is not None and elapsed > 0
        row['elapsed_seconds'] = elapsed
        row['accuracy_status'] = 'requires_visual_review_not_ground_truth_scored'
        rows.append(row)
        print(json.dumps({'index':index,'video':path.name,'start':first,'end':last,'elapsed':elapsed},ensure_ascii=False),flush=True)
    result = {'configuration': {k:str(v) if isinstance(v,Path) else v for k,v in vars(args).items()},
              'tesseract_version': subprocess.check_output(['tesseract','--version'],text=True).splitlines()[0],
              'videos':len(rows),'recognized_ordered_pairs':sum(r['recognized_ordered_pair'] for r in rows),
              'seconds':time.monotonic()-started,'results':rows}
    (args.output_dir/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    blocks = ['<!doctype html><meta charset="utf-8"><title>Endpoint OCR review</title><style>body{font-family:sans-serif}img{max-width:850px}article{border-bottom:1px solid #aaa;padding:15px}pre{white-space:pre-wrap}</style><h1>原始裁切圖與 OCR 輸出：須逐張核對</h1>']
    for row in rows:
        blocks.append('<article><h2>'+html.escape(Path(row['video']).name)+'</h2>')
        for side, endpoint in row['endpoints'].items():
            blocks.append('<h3>'+side+'</h3>')
            for attempt in endpoint['attempts']:
                if 'crop' in attempt:
                    blocks.append('<img src="'+html.escape(attempt['crop'])+'"><pre>'+html.escape(json.dumps(attempt['readings'],ensure_ascii=False,indent=2))+'</pre>')
        blocks.append('</article>')
    (args.output_dir/'review.html').write_text('\n'.join(blocks))

if __name__ == '__main__':
    main()
