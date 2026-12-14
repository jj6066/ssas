from dataclasses import dataclass,field
from pathlib import Path
import hashlib
import json
import numpy as np


def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda:handle.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def dump(path,value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')


def iou(a,b):
    a,b=np.asarray(a),np.asarray(b)
    inter=np.maximum(0,np.minimum(a[2:],b[2:])-np.maximum(a[:2],b[:2])).prod()
    union=np.maximum(0,a[2:]-a[:2]).prod()+np.maximum(0,b[2:]-b[:2]).prod()-inter
    return float(inter/union) if union>0 else 0.


def anchor(box):
    return np.asarray([(box[0]+box[2])/2,box[3]],float)


@dataclass
class Observation:
    index:int
    frame:int
    time:float
    box:np.ndarray
    confidence:float
    class_id:int
    group:int
    raw_id:int|None
    feature:np.ndarray
    road:np.ndarray|None=None
    lane:str|None=None


@dataclass
class Tracklet:
    id:int
    observations:list[Observation]=field(default_factory=list)
    gallery:list[np.ndarray]=field(default_factory=list)
    origin:str='observed'
    provisional_id:int|None=None
    competition:float=0.

    @property
    def first(self):return self.observations[0]
    @property
    def last(self):return self.observations[-1]

