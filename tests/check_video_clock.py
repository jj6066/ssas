"""Read-only real-video endpoint OCR check; no API/DB writes or analysis jobs."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'backend')]
from workers.video_intake_worker import validate_video, recognize, endpoint_window, UnreliableClock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file',type=Path,required=True)
    parser.add_argument('--timezone',required=True)
    parser.add_argument('--expected-status',choices=('confirmed','input_required'),required=True)
    parser.add_argument('--expected-start-at',type=datetime.fromisoformat)
    parser.add_argument('--expected-end-at',type=datetime.fromisoformat)
    args = parser.parse_args()
    if args.expected_status == 'confirmed' and not (args.expected_start_at and args.expected_end_at):
        parser.error('confirmed requires visually checked --expected-start-at and --expected-end-at')
    with tempfile.TemporaryDirectory(prefix='ssas-clock-check-') as temp:
        metadata,images = validate_video(args.file,Path(temp))
        print(json.dumps({'decoded_frames':metadata.frame_count,'extracted_frames':len(images)}),flush=True)
        try:
            anchors,evidence = recognize(images,args.timezone,metadata.frame_count,
                window_frames=endpoint_window(metadata.frame_count,metadata.fps))
            result = {'status':'confirmed','anchors':[(f,t.isoformat()) for f,t in anchors],
                      'evidence':evidence}
        except UnreliableClock as exc:
            result = {'status':'input_required','reason':str(exc)}
        print(json.dumps(result,ensure_ascii=False),flush=True)
        if result['status'] == 'confirmed' and (anchors[0][1] != args.expected_start_at or
                                                anchors[-1][1] != args.expected_end_at):
            raise SystemExit('OCR times differ from the visually checked expected endpoints')
        if result['status'] != args.expected_status:
            raise SystemExit('Unexpected OCR status')


if __name__ == '__main__':
    main()
