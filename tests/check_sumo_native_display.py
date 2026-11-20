"""Manual read-only native-display QA; writes only a caller-selected preview directory."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--worker-service', required=True)
    p.add_argument('--export-dir', type=Path, required=True)
    p.add_argument('--asset-dir', type=Path, required=True)
    p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--probe', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args()
    if not a.probe:
        pid = int(subprocess.check_output(['systemctl','show',a.worker_service,'-p','MainPID','--value'],text=True))
        process = Path('/proc')/str(pid)
        environment = dict(e.split('=',1) for e in (process/'environ').read_text().split('\0') if '=' in e)
        environment['PYTHONNOUSERSITE'] = '1'
        return subprocess.run([str((process/'exe').resolve()),str(Path(__file__).resolve()),
                               *sys.argv[1:],'--probe'],env=environment).returncode
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root/'aerialdata'))
    import cv2
    from sumo_display_export import network_canvas, digest
    from sumo_native_display import render_emoji_replay
    from video_hls import publish_hls_video
    subprocess.run([sys.executable,str(root/'workers/analysis_healthcheck.py')],check=True)
    a.output_dir.mkdir(parents=True,exist_ok=False)
    manifest = json.loads((a.export_dir/'display-manifest.json').read_text())
    rows = json.loads((a.export_dir/'source-observations.json').read_text())
    frames = sorted({row['frameid'] for row in rows})
    frameid = frames[len(frames)//2]
    selected = [{**row,'frameid':0} for row in rows if row['frameid']==frameid]
    image,_,_=network_canvas(a.export_dir/'net.xml',width=manifest['width'],height=manifest['height'],
        grid_meters=manifest['grid_meters'],evidence_path=a.output_dir/'native-render.json')
    cv2.imwrite(str(a.output_dir/'network.png'),image)
    render_emoji_replay(a.output_dir/'network.png',a.output_dir/'preview.mp4',selected,
        grid_meters=manifest['grid_meters'],fps=manifest['fps'],frame_count=1,
        car_icon=a.asset_dir/'car.png',motorcycle_icon=a.asset_dir/'motorcycle.png')
    publish_hls_video(a.output_dir/'preview.mp4',a.output_dir/'hls/index.m3u8')
    capture=cv2.VideoCapture(str(a.output_dir/'hls/index.m3u8'))
    ok,frame=capture.read();capture.release()
    if not ok: raise RuntimeError('Cannot decode preview HLS')
    cv2.imwrite(str(a.output_dir/'preview.png'),frame)
    result={'run_id':manifest['run_id'],'source_frame':frameid,'preview_frames':1,
            'vehicles':len(selected),'size':[frame.shape[1],frame.shape[0]],
            'network_sha256':digest(a.output_dir/'network.png'),
            'scope':'temporary preview only; no original media or database changes'}
    (a.output_dir/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
