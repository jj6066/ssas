from dataclasses import dataclass,field
import numpy as np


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
    feature:np.ndarray|None
    road:np.ndarray|None=None
    lane:str|None=None
    identity:int|None=None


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


def filter_detections(raw, contains, groups, nms_iou):
    """Keep original detection indices; audit exclusions and suppression."""
    lookup = {c:g for g,values in enumerate(groups) for c in values}
    if len(lookup) != sum(map(len,groups)):
        raise ValueError('Class groups overlap')
    keep, reasons = [], {}
    for i in sorted(range(len(raw)), key=lambda j:(-float(raw[j,4]),j)):
        row = raw[i]
        if not np.isfinite(row).all() or np.any(row[2:4] <= row[:2]):
            reasons[i] = ('invalid_box', None)
        elif int(row[5]) not in lookup:
            reasons[i] = ('excluded_class', None)
        elif not contains(row):
            reasons[i] = ('outside_roi', None)
        else:
            winner = next((k for k in keep if lookup[int(raw[k,5])] == lookup[int(row[5])]
                           and iou(raw[k,:4],row[:4]) > nms_iou), None)
            if winner is None:
                keep.append(i)
                reasons[i] = ('kept', None)
            else:
                reasons[i] = ('suppressed', winner)
    return sorted(keep), reasons, lookup
