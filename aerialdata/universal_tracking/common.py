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


def output_directory(path):
    path=Path(path).resolve()
    if path.exists() or path.is_relative_to('/var/www'):
        raise ValueError('Output must be new and outside /var/www')
    path.mkdir(parents=True)
    return path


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


def load_config(path,*,require_approved=True):
    c=json.loads(Path(path).read_text())
    if require_approved and c.get('status')!='approved_offline_trial':
        raise ValueError('Real-video execution requires an explicitly approved offline configuration')
    probabilities=['birth_confidence','clean_confidence','active_similarity','lost_similarity',
        'ambiguity_margin','unmatched_cost','max_foreground_overlap','offline_min_gallery_similarity',
        'offline_unmatched_cost']
    positive=['max_lost_frames','gallery_size','minimum_tracklet_observations','max_hypotheses',
        'hypothesis_window_frames','max_component_tracks','max_component_detections',
        'max_normalized_displacement','max_log_shape_change','offline_max_gap_frames',
        'offline_max_bidirectional_error_heights','offline_max_direction_degrees',
        'offline_max_velocity_change_heights_per_frame','offline_max_acceleration_change_heights_per_frame2']
    for key in probabilities:
        if not isinstance(c[key],(int,float)) or not np.isfinite(c[key]) or not 0<=c[key]<=1:
            raise ValueError(f'Invalid {key}')
    for key in positive:
        if not isinstance(c[key],(int,float)) or not np.isfinite(c[key]) or c[key]<=0:
            raise ValueError(f'Invalid {key}')
    for key in ['max_lost_frames','gallery_size','minimum_tracklet_observations','max_hypotheses',
                'hypothesis_window_frames','max_component_tracks','max_component_detections','offline_max_gap_frames']:
        if type(c[key]) is not int:raise ValueError(f'{key} must be an integer')
    if c['offline_min_gallery_similarity']>=1:
        raise ValueError('offline_min_gallery_similarity must be below one')
    required={'appearance','position','velocity','acceleration','direction','time','size','lane','bidirectional','competition'}
    if set(c['offline_weights'])!=required or any(not np.isfinite(v) or v<0 for v in c['offline_weights'].values()) or not np.isclose(sum(c['offline_weights'].values()),1):
        raise ValueError('Offline weights must be nonnegative and sum to one')
    return c
