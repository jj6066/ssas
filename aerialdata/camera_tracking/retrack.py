"""Automatic, evidence-based re-tracking of unresolved ROI observations only."""
from collections import Counter, defaultdict

import numpy as np

from .common import Tracklet, iou
from .measurements import redundant_measurements
from .passes import contiguous_end, predict, unique_pairs


def context(ps, rows, i):
    """The two sides of a cut; never fit through an old long occlusion."""
    window = ps.tracking['recovery_motion_window']
    limit = ps.tracking['continuity_max_gap_frames']
    left = contiguous_end(rows[max(0,i-window):i][::-1],limit)[::-1]
    right = contiguous_end(rows[i:i+window],limit)
    return left,right


def bridge(ps, left, right):
    la,fa = predict(left,ps.uv,len(left))
    lb,fb = predict(right,ps.uv,len(right))
    error = max(float(np.linalg.norm(fa(t)-fb(t))) for t in (left[-1].frame,right[0].frame))
    similarity = float(np.median(np.stack([o.feature for o in left]) @
                                 np.stack([o.feature for o in right]).T))
    return error,similarity,la[1]*lb[1]>0


def split_and_relink(ps, chains, nodes, owners, identity, links, events, next_id):
    """Break a persistent discontinuity only with two independent contradictions."""
    cfg = ps.c['retracking']
    minimum = ps.tracking['minimum_tracklet_observations']
    cuts = {}
    for key,rows in chains.items():
        for i in range(minimum,len(rows)-minimum+1):
            a,b = rows[i-1:i+1]
            if a.group!=b.group or b.frame-a.frame>ps.tracking['continuity_max_gap_frames']:
                continue
            jump = np.linalg.norm(ps.uv[a.index]-ps.uv[b.index])/(b.frame-a.frame)
            if jump<=ps.c['max_step'] or a.feature@b.feature>=cfg['max_split_similarity']:
                continue
            left,right = context(ps,rows,i)
            if min(len(left),len(right))<minimum:
                continue
            error,sim,_ = bridge(ps,left,right)
            if error>ps.c['max_step'] and sim<cfg['max_split_similarity']:
                cuts[key]=(i,left,right,error,sim)
                break

    # Cuts are evaluated together. Competing tails are left independent.
    choices = []
    for key,(_,left,_,_,_) in cuts.items():
        a = left[-1]
        for other,(_,_,right,_,_) in cuts.items():
            b = right[0]
            if key==other or a.group!=b.group or not 0<b.frame-a.frame<=ps.c['join_max_frames']:
                continue
            error,sim,direction = bridge(ps,left,right)
            if direction and error<=cfg['max_residual'] and sim>=cfg['min_similarity']:
                choices.append((ps.cost(error/cfg['max_residual'],sim),key,other))
    parents = {target:source for source,target,_ in unique_pairs(choices,ps.c['join_margin'])}
    tails = {}
    for key,(i,left,right,error,sim) in cuts.items():
        a,b = left[-1],right[0]
        src,dst = owners[a.index],owners[b.index]
        if src==dst:
            node = nodes[src]
            tail = [o for o in node.observations if o.frame>=b.frame]
            node.observations = [o for o in node.observations if o.frame<b.frame]
            dst = next_id
            next_id += 1
            nodes[dst] = Tracklet(dst,tail,origin='retracked')
            owners.update((o.index,dst) for o in tail)
            if src in links:
                links[dst] = links.pop(src)
        else:
            if links.pop(src,None)!=dst:
                raise ValueError('Inconsistent fragment boundary during retracking')
        tails[key] = dst
    # Detach every old edge before adding any new edge (including mutual swaps).
    for key,(i,left,right,error,sim) in cuts.items():
        dst = tails[key]
        if key in parents:
            vehicle = parents[key]
            source = owners[cuts[vehicle][1][-1].index]
            links[source] = dst
            events.append(dict(source=source,frame=cuts[vehicle][1][-1].frame+1,
                               reason='retracked_tail',recovery_trigger=True))
        else:
            vehicle = next_id
            next_id += 1
        for o in chains[key][i:]:
            identity[owners[o.index]] = vehicle
        ps.changes.append(dict(action='split',vehicle=key,after=right[0].frame,new_vehicle=vehicle,
                               error=error,similarity=sim,relinked=key in parents))
    return next_id


def slots(ps, rows):
    """Leave suspicious observations out of the fit. Include holes and both ends."""
    cfg = ps.c['retracking']
    suspect = set()
    for i,(a,b) in enumerate(zip(rows,rows[1:]),1):
        dt = b.frame-a.frame
        if dt>1 and dt<=ps.tracking['offline_max_gap_frames'] and a.group==b.group:
            left,right = context(ps,rows,i)
            if min(len(left),len(right))>=ps.c['minimum_clean_fit']:
                for frame in range(a.frame+1,b.frame):
                    yield frame,None,left,right,'gap'
        if (np.linalg.norm(ps.uv[a.index]-ps.uv[b.index])/dt>ps.c['extension_error']
                or a.feature@b.feature<ps.c['minimum_step_similarity']):
            suspect.update((i-1,i))
    for i in sorted(suspect):
        left,_ = context(ps,rows,i)
        _,right = context(ps,rows,i+1)
        yield rows[i].frame,rows[i],left,right,'replace'
    for start in (False,True):
        left,right = context(ps,rows,0 if start else len(rows))
        tip = rows[0] if start else rows[-1]
        for dt in range(1,cfg['endpoint_frames']+1):
            frame = tip.frame+(-dt if start else dt)
            if 0<=frame<len(ps.frames):
                yield frame,None,left,right,'endpoint'


def candidates(ps, chains, owners, changed):
    cfg = ps.c['retracking']
    limit = cfg['max_residual']
    choices, details = [], {}
    for key,rows in chains.items():
        for frame,old,left,right,kind in slots(ps,rows):
            if (key,frame) in changed:
                continue
            anchor = left[-1] if left else right[0]
            row = ps.frames[frame]
            redundant = redundant_measurements(row,ps.tracking)
            free = [o for o in row if o.group==anchor.group and o.index not in owners
                    and o.index not in ps.blocked and o.index not in redundant]
            if not free:
                continue
            sides = [r for r in (left,right) if len(r)>=ps.c['minimum_clean_fit']]
            if not sides or any(o.group!=anchor.group for r in sides for o in r):
                continue
            fit = sum(sides,[])
            velocity,model = predict(fit,ps.uv,len(fit))
            if not np.isfinite(velocity[1]) or abs(velocity[1])<ps.c['minimum_progress']:
                continue
            expected = model(frame)
            if old is not None:
                prior = float(np.linalg.norm(ps.uv[old.index]-expected))
                if old.group!=anchor.group or prior<=ps.c['extension_error']:
                    continue
            # A long gap needs the same direction on both sides. The measurements
            # themselves, never the fitted positions, go into the output.
            if kind=='gap' and any(predict(r,ps.uv,len(r))[0][1]*velocity[1]<=0 for r in sides):
                continue
            for o in free:
                error = float(np.linalg.norm(ps.uv[o.index]-expected))
                if not np.isfinite(error) or error>limit:
                    continue
                if any(np.linalg.norm(ps.uv[o.index]-ps.uv[x.index]) >
                       ps.c['max_step']*abs(frame-x.frame) for x in left[-1:]+right[:1]):
                    continue
                sim = float(min(np.median([o.feature@x.feature for x in side]) for side in sides))
                if not np.isfinite(sim) or sim<cfg['min_similarity']:
                    continue
                if old is not None:
                    previous = min(np.median([old.feature@x.feature for x in side]) for side in sides)
                    if sim<previous or ps.cost(prior/limit,previous)-ps.cost(error/limit,sim)<ps.c['join_margin']:
                        continue
                if kind=='endpoint':
                    if ps.occupied(o,owners) or o.feature@anchor.feature<ps.c['extension_min_similarity']:
                        continue
                    if abs(frame-anchor.frame)==1 and iou(o.box,anchor.box)<=0:
                        continue
                cost = ps.cost(error/limit,sim)
                choices.append((cost,(key,frame),o.index))
                details[key,frame,o.index]=(o,old,owners[old.index if old else anchor.index],kind,error,sim)
    return choices,details


def reassign(ps, chains, nodes, owners, changed):
    choices,details = candidates(ps,chains,owners,changed)
    selected = list(unique_pairs(choices,ps.c['join_margin']))
    support = defaultdict(list)
    for (key,f),idx,_ in selected:
        if details[key,f,idx][3]=='endpoint':
            support[key,f<chains[key][0].frame].append(f)
    for (key,f),idx,cost in selected:
        o,old,fragment,kind,error,sim = details[key,f,idx]
        if kind=='endpoint':
            # A non-adjacent extension needs a local group of compatible boxes.
            distance = min(abs(f-chains[key][0].frame),abs(f-chains[key][-1].frame))
            if distance>1 and sum(abs(f-t)<=ps.tracking['continuity_max_gap_frames']
                                  for t in support[key,f<chains[key][0].frame])<ps.c['minimum_clean_fit']:
                continue
        if ps.occupied(o,owners):
            continue
        node = nodes[fragment]
        if old is not None:
            del owners[old.index]
            node.observations = [x for x in node.observations if x.index!=old.index]
        node.observations.append(o)
        node.observations.sort(key=lambda x:x.frame)
        owners[idx] = fragment
        changed.add((key,f))
        ps.changes.append(dict(action=kind,vehicle=key,frame=f,observation=idx,
                               released=old.index if old else None,error=error,similarity=sim,cost=cost))


def retrack(ps, nodes, owners, identity, links, events, report, next_id):
    """Work from real detections after short fragments have released their boxes."""
    index = {n.id:n for n in nodes}
    next_id = max(next_id,max(index,default=0)+1,max(identity.values(),default=0)+1)
    changed = set()
    first = len(ps.changes)
    cap = ps.c['retracking']['max_rounds']
    rounds = report['rounds']
    for iteration in range(cap+1):
        chains = defaultdict(list)
        for row in ps.frames:
            for o in row:
                if o.index in owners:
                    key = identity[owners[o.index]]
                    if key not in ps.locked:
                        chains[key].append(o)
        number = len(rounds)+1
        verdict,new = ps.freeze(chains,number)
        start = len(ps.changes)
        if iteration<cap:
            next_id = split_and_relink(ps,chains,index,owners,identity,links,events,next_id)
            if len(ps.changes)==start:
                reassign(ps,chains,index,owners,changed)
        rounds.append(dict(round=number,stage='retrack',locked=new,remaining=len(chains),
                           decisions=verdict,changes=ps.changes[start:]))
        if len(ps.changes)==start:
            break
    nodes[:] = list(index.values())
    report['unresolved'] = {k:verdict[k] for k in chains}
    report['initial_stop'] = report['stop']
    report['stop'] = 'round_limit' if iteration==cap else 'no_more_matches'
    report['retracking'] = dict(actions=dict(Counter(item['action'] for item in ps.changes[first:])),
                                rounds_with_changes=iteration,checks=iteration+1,stop=report['stop'])
    assert set(owners)=={o.index for node in nodes for o in node.observations}
    assert all(owners[o.index]==node.id for node in nodes for o in node.observations)
    assert len(links)==len(set(links.values()))
    assert all(identity[a]==identity[b] and index[a].last.frame<index[b].first.frame
               for a,b in links.items())
    for key,item in ps.locked.items():
        assert set(item['observations'])=={i for i,n in owners.items() if identity[n]==key}


def quality_report(ps, report, owners, identity):
    """Machine-readable per-video checks. No case-specific labels are inputs."""
    tracks = defaultdict(list)
    for frame in ps.frames:
        for o in frame:
            if o.index in owners:
                tracks[identity[owners[o.index]]].append(o)
    results = {}
    for key,rows in tracks.items():
        times = np.array([o.frame for o in rows])
        steps = np.diff(times)
        assert np.all(steps>0)
        uv = np.array([ps.uv[o.index] for o in rows])
        jumps = np.linalg.norm(np.diff(uv,axis=0),axis=1)/steps
        appearance = np.array([a.feature@b.feature for a,b in zip(rows,rows[1:])])
        status = 'locked' if key in ps.locked else report['unresolved'][key]['reason']
        results[key] = dict(status=status,observations=len(rows),first=rows[0].frame,last=rows[-1].frame,
            clip_boundary=bool(times[0]==0 or times[-1]==len(ps.frames)-1),
            missing_frames=int(times[-1]-times[0]+1-len(rows)),
            longest_gap=int(steps.max(initial=1)-1),
            jump_frames=times[1:][jumps>ps.c['max_step']].tolist(),
            appearance_breaks=times[1:][appearance<ps.c['minimum_step_similarity']].tolist())
    return dict(status_counts=dict(Counter(item['status'] for item in results.values())),
                assigned=len(owners),unassigned=sum(map(len,ps.frames))-len(owners),
                retracking=report['retracking'],tracks=results)
