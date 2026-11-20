#!/usr/bin/env python3
"""Manual, read-only SAM3 smoke test using the live worker's environment.

No jobs are submitted and no analysis/media/DB rows are changed. The child uses
the same environment builder as Pipeline, including user-site isolation.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker-service', required=True)
    parser.add_argument('--run-id', type=UUID, required=True)
    parser.add_argument('--probe', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'aerialdata'))
    from full_analysis import _connect, _subprocess_environment, _worker_credentials, load_pipeline_context

    if not args.probe:
        pid = int(subprocess.check_output(
            ['systemctl', 'show', args.worker_service, '-p', 'MainPID', '--value'], text=True))
        process = Path('/proc') / str(pid)
        environment = dict(entry.split('=', 1) for entry in
                           (process / 'environ').read_text().split('\0') if '=' in entry)
        python = str((process / 'exe').resolve(strict=True))
        os.environ.clear()
        os.environ.update(environment)
        dsn, password = _worker_credentials()
        return subprocess.run([python, str(Path(__file__).resolve()), '--probe',
                               '--worker-service', args.worker_service,
                               '--run-id', str(args.run_id)],
                              env=_subprocess_environment(dsn, password), check=False).returncode

    subprocess.run([sys.executable, str(root / 'workers' / 'analysis_healthcheck.py')], check=True)
    import cv2
    import torch
    import torchvision
    from road_semantic_renderer import LocalSam3, read_config
    dsn, password = _worker_credentials()
    with _connect(dsn, password) as connection:
        connection.execute('SET TRANSACTION READ ONLY')
        context = load_pipeline_context(connection, args.run_id, analysis_root=root / 'aerialdata')
    config = read_config(Path(os.environ['SSAS_ROAD_RENDER_CONFIG']))
    capture = cv2.VideoCapture(str(context.source_video))
    try:
        frame = int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) // 2
        capture.set(cv2.CAP_PROP_POS_FRAMES, frame)
        ok, source = capture.read()
        if not ok:
            raise RuntimeError('Cannot read source video median frame')
    finally:
        capture.release()
    model = LocalSam3(Path(config['model_path']), device=config['device'])
    try:
        mask, scores = model(source, config['prompts']['road'][0])
        if mask.shape != source.shape[:2] or not mask.any():
            raise RuntimeError('Road inference returned empty or mismatched mask')
        print(json.dumps({'status': 'passed', 'run_id': str(args.run_id), 'frame': frame,
                          'torch': torch.__file__, 'torchvision': torchvision.__file__,
                          'road_pixels': int(mask.sum()), 'scores': scores}))
    finally:
        model.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
