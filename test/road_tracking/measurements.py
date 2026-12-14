"""Recognize nested duplicate detections without deleting source evidence."""
import numpy as np
from .common import anchor


def containment(u,v):
    intersection=np.maximum(0,np.minimum(u[2:],v[2:])-np.maximum(u[:2],v[:2])).prod()
    return intersection/min((u[2:]-u[:2]).prod(),(v[2:]-v[:2]).prod())


def equivalent(a,b,c):
    if a.class_id!=b.class_id:return False
    wa=a.box[2:]-a.box[:2];wb=b.box[2:]-b.box[:2]
    contained=containment(a.box,b.box)
    distance=float(np.linalg.norm((anchor(a.box)-anchor(b.box))/np.minimum(wa,wb)))
    return contained>=c['duplicate_min_containment'] and distance<=c['duplicate_max_anchor_distance']


def redundant_measurements(observations,c):
    """Only lower-confidence, sub-birth-score duplicates are set aside.

    Two confident vehicles are never collapsed by this rule. Every detector row
    remains persisted; this is an association exclusion with an explicit reason.
    """
    kept=[];redundant={}
    for obs in sorted(observations,key=lambda o:(-o.confidence,o.index)):
        parent=next((other for other in kept if obs.confidence<c['birth_confidence']
                     and equivalent(obs,other,c)),None)
        if parent is None:kept.append(obs)
        else:redundant[obs.index]=parent.index
    return redundant
