"""Local model adapters. No automatic weights download or application imports."""
import importlib.util
from pathlib import Path
import cv2
import numpy as np
import torch


class AppearanceEncoder:
    def __init__(self, source, weights, device, batch_size):
        spec = importlib.util.spec_from_file_location('road_tracking_osnet', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        state = torch.load(weights, map_location='cpu', weights_only=True)
        self.model = module.osnet_x1_0(num_classes=state['classifier.weight'].shape[0], pretrained=False)
        self.model.load_state_dict(state, strict=True)
        self.model.eval().to(device)
        self.device, self.batch_size = device, batch_size

    def encode(self, image, boxes):
        if not len(boxes):
            return np.empty((0, 512), np.float32)
        crops = []
        height, width = image.shape[:2]
        for box in boxes:
            x1,y1,x2,y2 = np.round(box[:4]).astype(int)
            x1,x2 = np.clip([x1,x2], 0, width)
            y1,y2 = np.clip([y1,y2], 0, height)
            if x2 <= x1 or y2 <= y1:
                raise ValueError('Empty appearance crop')
            # Existing OSNet model input and official ImageNet normalization.
            crop = cv2.resize(image[y1:y2,x1:x2], (128,256))
            crops.append(crop[:,:,::-1].transpose(2,0,1).copy())
        outputs = []
        for start in range(0,len(crops),self.batch_size):
            x = torch.as_tensor(np.stack(crops[start:start+self.batch_size]),
                                dtype=torch.float32, device=self.device) / 255.
            x = (x-x.new_tensor([.485,.456,.406])[None,:,None,None]) / x.new_tensor([.229,.224,.225])[None,:,None,None]
            with torch.inference_mode():
                outputs.append(torch.nn.functional.normalize(self.model(x),dim=1).cpu().numpy())
        return np.concatenate(outputs)


def load_detector(config):
    from ultralytics import YOLO
    if not Path(config['model']).is_file():
        raise ValueError('Detector weights must exist locally')
    return YOLO(config['model'])
