"""Small CPU YOLOv10n detector and OSNet appearance-embedding wrappers.

Detection ONNX: onnx-community/yolov10n (Hugging Face), 640x640, end-to-end.
ReID ONNX: anriha/osnet_x0_25_msmt17 (Hugging Face community export).
This module does not implement BoT-SORT; it exposes detections and features.
"""
from pathlib import Path
import cv2
import numpy as np
import onnxruntime as ort


MODELS = Path(__file__).resolve().parent.parent / 'models'


def _session(path, threads=2):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])


class Detector:
    def __init__(self, path=None, threads=2):
        self.session = _session(path or MODELS / 'yolov10n.onnx', threads)
        self.input_name = self.session.get_inputs()[0].name

    def detect(self, bgr, confidence=0.08, classes=(0, 3)):
        """Return N x 6 float32: x1,y1,x2,y2,confidence,COCO class.

        Coordinates are local to the supplied image. May be used on an ROI.
        RGB, /255, centered letterbox 114; output is already end-to-end.
        """
        h, w = bgr.shape[:2]
        scale = 640.0 / max(h, w)
        nw, nh = round(w * scale), round(h * scale)
        resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
        dx, dy = (640 - nw) // 2, (640 - nh) // 2
        letterbox = np.full((640, 640, 3), 114, np.uint8)
        letterbox[dy:dy + nh, dx:dx + nw] = resized
        x = np.ascontiguousarray(letterbox[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
        rows = self.session.run(None, {self.input_name: x})[0][0]
        keep = rows[:, 4] >= confidence
        if classes is not None:
            keep &= np.isin(rows[:, 5].astype(int), list(classes))
        rows = rows[keep].copy()
        rows[:, [0, 2]] = (rows[:, [0, 2]] - dx) / scale
        rows[:, [1, 3]] = (rows[:, [1, 3]] - dy) / scale
        rows[:, [0, 2]] = rows[:, [0, 2]].clip(0, w)
        rows[:, [1, 3]] = rows[:, [1, 3]].clip(0, h)
        return rows[(rows[:, 2] - rows[:, 0] > 1) & (rows[:, 3] - rows[:, 1] > 1)]


class AppearanceEncoder:
    def __init__(self, path=None, threads=2):
        self.session = _session(path or MODELS / 'osnet_x0_25_msmt17.onnx', threads)
        self.input_name = self.session.get_inputs()[0].name
        shape = self.session.get_inputs()[0].shape
        self.batch = shape[0] if isinstance(shape[0], int) else 16
        self.height, self.width = int(shape[2]), int(shape[3])
        self.mean = np.array([0.485, 0.456, 0.406], np.float32)
        self.std = np.array([0.229, 0.224, 0.225], np.float32)

    def encode(self, bgr, boxes):
        """Return L2-normalized 512-D vectors from unannotated BGR crops.

        RGB resize 128x256, /255, ImageNet channel normalization. Fixed-batch
        export is padded to 16; outputs for padding are discarded.
        """
        if len(boxes) == 0:
            return np.zeros((0, 512), np.float32)
        h, w = bgr.shape[:2]
        crops = []
        for box in boxes:
            x1, y1, x2, y2 = np.round(box[:4]).astype(int)
            x1, x2 = np.clip([x1, x2], 0, w)
            y1, y2 = np.clip([y1, y2], 0, h)
            if x2 <= x1 or y2 <= y1:
                crop = np.zeros((self.height, self.width, 3), np.uint8)
            else:
                crop = cv2.resize(bgr[y1:y2, x1:x2], (self.width, self.height), interpolation=cv2.INTER_LINEAR)
            rgb = crop[:, :, ::-1].astype(np.float32) / 255.0
            crops.append(((rgb - self.mean) / self.std).transpose(2, 0, 1))
        features = []
        for start in range(0, len(crops), self.batch):
            batch = crops[start:start + self.batch]
            x = np.zeros((self.batch, 3, self.height, self.width), np.float32)
            x[:len(batch)] = batch
            out = self.session.run(None, {self.input_name: x})[0][:len(batch)]
            out = out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)
            features.append(out)
        return np.concatenate(features).astype(np.float32)
