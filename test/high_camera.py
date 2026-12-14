#!/home/eric/anaconda3/envs/earth/bin/python -sB
"""讀取一份道路影片 JSON，完成高位相機偵測、追蹤與影片輸出。"""
import argparse
import hashlib
import json
import math
from pathlib import Path

import cv2

import high_camera_detect
import run_high_camera
from road_tracking.common import digest


def frame_range(fps, total, start_seconds, max_seconds):
    if not math.isfinite(fps) or fps <= 0 or total <= 0:
        raise ValueError('無法讀取影片幀率或總幀數')
    for name, value in [('start_seconds', start_seconds), ('max_seconds', max_seconds)]:
        if name == 'max_seconds' and value is None:
            continue
        if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
            raise ValueError(f'{name} 必須是非負秒數')
    start = round(start_seconds * fps)
    count = total - start
    if max_seconds is not None:
        count = min(count, round(max_seconds * fps))
    if count <= 0:
        raise ValueError('指定時間沒有可處理的影片幀')
    return start, count


def run_case(path):
    path = path.resolve()
    case = json.loads(path.read_text())
    required = {'video', 'lt', 'rt', 'lb', 'rb', 'max_seconds'}
    if not isinstance(case, dict) or not required.issubset(case):
        raise ValueError('JSON 需要 video、max_seconds、lt、rt、lb、rb')
    if not isinstance(case['video'], str) or not case['video'].strip():
        raise ValueError('video 必須是影片路徑')
    video = (path.parent / case['video']).resolve()
    if not video.is_file():
        raise ValueError(f'找不到影片 {video}')
    cap = cv2.VideoCapture(str(video))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        start, count = frame_range(fps, int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
                                   case.get('start_seconds', 0), case['max_seconds'])
    finally:
        cap.release()

    root = Path(__file__).resolve().parent
    settings = root/'high_camera_trial.json'
    cfg = json.loads(settings.read_text())
    mode = cfg['mode']
    # Keep the output stable for the same input. A different clip, road or model
    # must never inherit a previous video's detections.
    video_sha = digest(video)
    model_sha = digest(cfg['model'])
    identity = [str(video), video_sha, start, count, model_sha,
                [case[k] for k in ('lt','rt','lb','rb')], cfg['batch'],
                {k: cfg[k] for k in run_high_camera.DETECTOR_KEYS}]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    out = (root / cfg['output_root'] / f'{video.stem}-{key[:12]}').resolve()
    if root not in out.parents:
        raise ValueError('實驗結果只能寫入 test/ 目錄')
    print(f'{video.name}  {fps:g} FPS  第 {start}–{start+count-1} 幀  {count/fps:g} 秒', flush=True)
    if (out/'run.json').is_file():
        run = json.loads((out/'run.json').read_text())
        if (run['video_sha256'] != video_sha or run['model_sha256'] != model_sha
                or (run['start'], run['count']) != (start, count)):
            raise ValueError('快取與影片、模型或時間範圍不符')
        print('使用已完成的偵測快取', flush=True)
    else:
        args = ['--video', str(video), '--roi', str(path), '--config', str(settings),
                '--output', str(out), '--start', str(start), '--count', str(count),
                '--batch', str(cfg['batch'])]
        if (out/'input.json').is_file():
            args.append('--resume')
        print('執行多尺度偵測', flush=True)
        high_camera_detect.main(args)
    print('追蹤及輸出影片', flush=True)
    run_high_camera.main(['--run', str(out), '--config', str(settings),
                          '--only', mode, '--render', mode])
    print('影片', out/f'{mode}.mp4')
    print('軌跡', out/'assigned.csv')
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', type=Path, help='影片設定 JSON')
    try:
        run_case(parser.parse_args().case)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
