"""GPU capability check; synthetic input only, no real-video tracking or tuning."""
import argparse
import json
import os
from pathlib import Path
import time


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True,help='Read local model paths only')
    parser.add_argument('--device',required=True,help='CUDA index, e.g. 0')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parent
    out=args.output.resolve()
    if not out.is_relative_to(root) or out==root or out.exists():
        parser.error('Use a new output directory under test/')
    out.mkdir(parents=True)
    (out/'runtime').mkdir()
    os.environ['YOLO_CONFIG_DIR']=str(out/'runtime')
    result=dict(status='running',kind='synthetic_gpu_check_not_real_video_tracking')
    began=time.monotonic()
    try:
        import numpy as np
        import torch
        import torchvision
        from torchvision.ops import nms
        from road_tracking.backends import AppearanceEncoder,load_detector
        config=json.loads(args.config.read_text())
        result.update(torch=torch.__version__,torchvision=torchvision.__version__,
                      compiled_cuda=torch.version.cuda,cuda_available=torch.cuda.is_available(),
                      device_nodes=[str(p) for p in Path('/dev').glob('nvidia*')])
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA unavailable in this execution environment')
        device=torch.device('cuda:'+args.device)
        result['gpu']=torch.cuda.get_device_name(device)
        x=torch.arange(16,dtype=torch.float32,device=device).reshape(4,4)
        product=x@x.T
        torch.cuda.synchronize(device)
        torch.testing.assert_close(product.cpu(),x.cpu()@x.cpu().T)
        result['cuda_tensor_math']='passed'
        boxes=torch.tensor([[0.,0.,10.,10.],[0.,0.,10.,10.]],device=device)
        keep=nms(boxes,torch.tensor([.9,.8],device=device),.5)
        assert keep.cpu().tolist()==[0]
        result['cuda_nms']='passed'
        detector=load_detector(config)
        image=np.zeros((1080,1920,3),np.uint8)
        detector.predict(image,device=args.device,verbose=False,save=False)
        assert next(detector.model.parameters()).is_cuda
        result['detector_device']=str(next(detector.model.parameters()).device)
        result['detector_scale']=detector.model.yaml.get('scale')
        # One synthetic crop: batch size is a smoke-test shape, not a tracking gate.
        encoder=AppearanceEncoder(config['appearance_source'],config['appearance_weights'],str(device),1)
        features=encoder.encode(image,np.array([[0,0,128,256]],float))
        assert features.shape==(1,512) and np.isfinite(features).all()
        assert next(encoder.model.parameters()).is_cuda
        torch.cuda.synchronize(device)
        result.update(appearance_device=str(next(encoder.model.parameters()).device),
                      appearance_feature_shape=list(features.shape),
                      peak_allocated_bytes=torch.cuda.max_memory_allocated(device),status='succeeded')
    except BaseException as exc:
        result.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        result['elapsed_seconds']=time.monotonic()-began
        (out/'gpu-check.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result,indent=2),flush=True)


if __name__=='__main__':
    main()
