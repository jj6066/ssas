#!/usr/bin/env python3
"""Check the worker's real environment without printing or persisting secrets."""
import argparse
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--require-active', action='store_true', help='Require the running service to already enable isolation')
    args = parser.parse_args()
    pid = subprocess.check_output(['systemctl', 'show', 'ssas-analysis-worker.service', '-p', 'MainPID', '--value'], text=True).strip()
    env = dict(entry.decode().split('=', 1) for entry in (Path('/proc') / pid / 'environ').read_bytes().split(b'\0') if b'=' in entry)
    if args.require_active and env.get('PYTHONNOUSERSITE') != '1':
        raise SystemExit('Running worker does not have PYTHONNOUSERSITE=1')
    env['PYTHONNOUSERSITE'] = '1'
    root = Path(__file__).resolve().parents[1]
    python = str(Path('/proc') / pid / 'exe')
    # Resolve the executable so child interpreter discovers the correct conda prefix.
    python = str(Path(python).resolve(strict=True))
    subprocess.run([python, str(root / 'workers/analysis_healthcheck.py')], env=env, cwd=root / 'aerialdata', check=True)
    subprocess.run([python, '-c', '''import torch, torchvision
from torchvision.ops import nms
print('Torch:', torch.__version__, 'TorchVision:', torchvision.__version__)
for device in ('cpu', 'cuda'):
    boxes=torch.tensor([[0.,0.,10.,10.],[1.,1.,9.,9.],[20.,20.,30.,30.]],device=device)
    scores=torch.tensor([.9,.8,.7],device=device)
    assert nms(boxes,scores,.5).cpu().tolist()==[0,2]
    print(device, 'NMS passed')
'''], env=env, cwd=root, check=True)


if __name__ == '__main__':
    main()
