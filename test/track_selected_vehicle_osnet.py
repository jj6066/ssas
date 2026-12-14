"""Single vehicle OSNet replay; use an explicit seed and its compatible class group."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import cv2
import numpy as np
from track_all_osnet import Target
from track_target import make_record, write_csv


def single(data, seed, classes):
    boxes,features=data['detections'],data['features']
    first,index=seed['frame'],seed['detection_index']
    target=Target(seed['track_id'],first,index,boxes,features,seed['group'])
    rows=[make_record(i,'NOT_INITIALIZED') for i in range(first)]
    rows.append(make_record(first,'INITIALIZED',boxes[index,:4],boxes[index],app=1.,det_idx=index,gallery_update=True))
    offsets=np.r_[0,np.cumsum(data['counts'])]
    for frame in range(first+1,len(data['counts'])):
        if target.expired:
            rows.append(make_record(frame,'EXPIRED'));continue
        ids=np.arange(offsets[frame],offsets[frame+1])
        ids=ids[np.isin(boxes[ids,5],classes)&(boxes[ids,4]>=.10)]
        best,margin=target.rank(boxes,features,ids)
        r=target.miss() if best is None else target.accept(frame,best,boxes,features,ids)
        j=r['detection_index']
        rows.append(make_record(frame,r['state'],r['bbox'],None if j is None else boxes[j],
            app=r['appearance_similarity'],score=r['association_score'],margin=margin if j is not None else None,
            det_idx=j,gallery_update=r['gallery_updated'],gap=r['gap_frames']))
    for r in rows:r['time_s']=round(r['frame']/float(data['fps']),6)
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--result',type=Path,required=True)
    p.add_argument('--track-id',type=int,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--review-samples',type=int,required=True)
    a=p.parse_args()
    out=a.output.resolve()
    if out.exists() or out.is_relative_to(Path('/var/www')) or a.review_samples<2:
        p.error('Use a new output outside /var/www and at least two review samples')
    source=json.loads((a.result/'summary.json').read_text())
    prior=json.loads((a.result/'tracks.json').read_text())
    seeds=[r for r in prior if r['track_id']==a.track_id and r['detection_index'] is not None]
    if not seeds:p.error('No observed seed for selected ID')
    seed=min(seeds,key=lambda r:r['frame'])
    with np.load(a.result/'all_detections_osnet.npz') as archive:
        data={k:archive[k] for k in archive.files}
    classes=source['groups'][seed['group']]
    if 0 in classes:p.error('Choose a vehicle track, not a person track')
    preserved=[Path(__file__).with_name(n) for n in ('track_target.py','track_all_osnet.py','track_selected_osnet.py','tarj.py')]
    hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in preserved}
    rows=single(data,seed,classes)
    observed=[r for r in rows if r['detection_index'] is not None]
    assert rows[seed['frame']]['detection_index']==seed['detection_index']
    assert all(int(data['detections'][r['detection_index'],5]) in classes for r in observed)
    out.mkdir(parents=True)
    (out/'appearance.json').write_text(json.dumps(rows,indent=2)+'\n')
    write_csv(out/'appearance.csv',rows)
    label=f'V{a.track_id}'
    summary=dict(status='running',source_result=str(a.result.resolve()),video=source['inputs']['video'],
        source_track_id=a.track_id,seed=seed,classes=classes,frames=len(rows),fps=float(data['fps']),
        preserved_program_hashes=hashes,observed_frames=len(observed),last_observed_frame=observed[-1]['frame'],
        last_observed_seconds=observed[-1]['time_s'],states=dict(Counter(r['state'] for r in rows)),
        method='Supplied appearance score, gallery and motion rules; one vehicle, no competing tracks',
        limitations=['Vehicle-compatible classes replace the original person-only candidate filter',
            'Supplied person-trained OSNet, no plate OCR; accepted matches are not identity ground truth',
            'No observation interpolation; rendered trail across gaps is only illustrative'])
    try:
        subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('render_target.py')),
            '--video',summary['video'],'--tracks',str(out/'appearance.json'),'--out',str(out/'tracking.mp4'),
            '--title',label+'｜YOLO26＋OSNet 單車追蹤','--target-label',label,'--seed-frame',str(seed['frame'])],check=True)
        subprocess.run(['ffmpeg','-v','error','-i',str(out/'tracking.mp4'),'-f','null','-'],check=True)
        probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-select_streams','v:0',
            '-show_entries','stream=codec_name,pix_fmt,nb_read_frames,duration','-of','json',str(out/'tracking.mp4')],text=True))
        assert int(probe['streams'][0]['nb_read_frames'])==len(rows)
        selected={observed[int(i)]['frame'] for i in np.linspace(0,len(observed)-1,a.review_samples,dtype=int)}
        selected.update(r['frame'] for r in rows if r['state']=='REACQUIRED')
        cap=cv2.VideoCapture(summary['video']);tiles=[]
        for frame in sorted(selected):
            cap.set(cv2.CAP_PROP_POS_FRAMES,frame);ok,image=cap.read();assert ok
            x1,y1,x2,y2=np.round(rows[frame]['bbox']).astype(int)
            crop=image[max(0,y1):min(image.shape[0],y2),max(0,x1):min(image.shape[1],x2)]
            assert crop.size
            tile=np.zeros((250,400,3),np.uint8)
            scale=min(400/crop.shape[1],210/crop.shape[0])
            crop=cv2.resize(crop,(max(1,round(crop.shape[1]*scale)),max(1,round(crop.shape[0]*scale))))
            tile[40:40+crop.shape[0],:crop.shape[1]]=crop
            cv2.putText(tile,f'{label} frame {frame} '+rows[frame]['state'],(5,25),cv2.FONT_HERSHEY_SIMPLEX,.48,(255,255,255),1)
            tiles.append(tile)
        cap.release()
        if len(tiles)%2:tiles.append(np.zeros_like(tiles[0]))
        sheet=np.vstack([np.hstack(tiles[i:i+2]) for i in range(0,len(tiles),2)])
        assert cv2.imwrite(str(out/'review.jpg'),sheet)
        assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in hashes.items())
        summary.update(status='succeeded',review_frames=sorted(selected),video_validation=probe)
    except BaseException as exc:
        summary.update(status='failed',error=f'{type(exc).__name__}: {exc}');raise
    finally:
        (out/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(summary,indent=2,ensure_ascii=False))


if __name__=='__main__':main()
