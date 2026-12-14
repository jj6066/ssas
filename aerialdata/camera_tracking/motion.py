"""Image association landmarks; raw ground anchors in output are never changed."""
import numpy as np


def point(box,kind):
    y={'bottom':box[3],'center':(box[1]+box[3])/2,'top':box[1]}[kind]
    return np.array([(box[0]+box[2])/2,y],float)


def fit(rows,kind):
    times=np.array([o.frame for o in rows],float)
    origin=times.mean();t=times-origin
    positions=np.array([point(o.box,kind) for o in rows])
    if len(rows)>1:
        slopes=[(positions[j]-positions[i])/(t[j]-t[i])
                for i in range(len(rows)) for j in range(i+1,len(rows))]
        velocity=np.median(slopes,axis=0)
    else:velocity=np.zeros(2)
    intercept=np.median(positions-t[:,None]*velocity,axis=0)
    scale=np.median([o.box[2:]-o.box[:2] for o in rows],axis=0)
    residual=float(np.median(np.linalg.norm((positions-intercept-t[:,None]*velocity)/scale,axis=1)))
    return dict(kind=kind,origin=origin,intercept=intercept,velocity=velocity,
                scale=scale,residual=residual)


def position(model,frame):
    return model['intercept']+model['velocity']*(frame-model['origin'])


def stable_model(rows):
    # Determined by within-segment noise, never by which bridge is cheapest.
    # Prefer the raw bottom centre on exact ties.
    return min((fit(rows,k) for k in ('bottom','center','top')),key=lambda m:m['residual'])


def paired_models(a,b,window):
    pairs=[(fit(a.observations[-window:],k),fit(b.observations[:window],k))
           for k in ('bottom','center','top')]
    return min(pairs,key=lambda p:p[0]['residual']+p[1]['residual'])
