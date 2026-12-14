"""Repeated association on the remaining observations of a two-way road."""
from collections import defaultdict
import cv2
import numpy as np

from .common import anchor, dump, iou
from .matching import clean_crop
from .measurements import equivalent, redundant_measurements
from .motion import fit, position


def project(matrix, point):
    x, y, w = matrix @ (*point, 1.)
    return np.array([x/w, y/w]) if w else np.full(2, np.inf)


def predict(rows, uv, window):
    """Robust linear motion on the unit quadrilateral, in either time order."""
    rows = rows[-window:]
    t = np.array([o.frame for o in rows])
    points = np.array([uv[o.index] for o in rows])
    i, j = np.triu_indices(len(rows), 1)
    velocity = np.median((points[j]-points[i])/(t[j]-t[i])[:, None], axis=0)
    center = np.median(points - (t-t[-1])[:, None]*velocity, axis=0)
    return velocity, lambda frame: center + (frame-t[-1])*velocity


def unique_pairs(proposals, margin):
    """Require both endpoints to prefer one another over every alternative."""
    outgoing, incoming = defaultdict(list), defaultdict(list)
    for cost, a, b in proposals:
        outgoing[a].append(cost)
        incoming[b].append(cost)
    for cost, a, b in sorted(proposals):
        if all(len(values)==1 or sorted(values)[1]-cost >= margin
               for values in (outgoing[a], incoming[b])):
            yield a, b, cost


class Passes:
    def __init__(self, frames, polygon, db, config):
        self.frames = frames
        self.tracking = config['tracking']
        self.c = self.tracking['passes']
        self.matrix = cv2.getPerspectiveTransform(np.float32(polygon),
                         np.float32([[0,0], [1,0], [1,1], [0,1]]))
        self.uv = {o.index: project(self.matrix, anchor(o.box)) for row in frames for o in row}
        self.outside = defaultdict(list)
        groups = {cls:g for g, classes in enumerate(config['class_groups']) for cls in classes}
        for f, i, *box, cls in db.execute("""SELECT frame,det_index,x1,y1,x2,y2,class_id
                FROM detection WHERE filter_reason='outside_roi' ORDER BY confidence DESC"""):
            if cls in groups:
                self.outside[f, groups[cls]].append((i, np.array(box)))
        self.blocked = set()
        self.reserved_boxes = []
        self.locked = {}
        self.changes = []

    def boundary(self, rows, edge):
        # rows end at the last inside detection in the direction of search.
        tip = rows[-1]
        step = 1 if rows[-2].frame < tip.frame else -1
        model = fit(rows[-self.tracking['motion_history']:], 'bottom')
        start = project(self.matrix, np.rint(anchor(tip.box)))
        if abs(start[1]-edge) > self.c['edge_max_roi_distance']:
            return None
        for n in range(1, self.c['edge_window_frames']+1):
            f = tip.frame + step*n
            matches = []
            for i, box in self.outside[f, tip.group]:
                end = project(self.matrix, np.rint(anchor(box)))
                if (end[1]-edge)*(2*edge-1) <= 0 or end[1] == start[1]:
                    continue
                # Mask rasterization can put an inside pixel just beyond a line.
                fraction = max(0., (edge-start[1])/(end[1]-start[1]))
                cross = start[0] + fraction*(end[0]-start[0])
                if not 0 <= cross <= 1:
                    continue
                error = np.linalg.norm((anchor(box)-position(model, f))/model['scale'])
                if error <= self.c['edge_max_error_boxes'] and iou(tip.box, box) >= self.tracking['continuity_min_iou']:
                    matches.append((float(error), i, box))
            if matches:
                error, i, best = min(matches, key=lambda item:item[:2])
                # Multiple near-identical raw predictions can precede ROI NMS.
                if any(iou(best, other) < self.tracking['continuity_min_iou']
                       for _, _, other in matches):
                    return None
                if any(iou(best, box) >= self.tracking['continuity_min_iou']
                       for frame, group, box in self.reserved_boxes if frame==f and group==tip.group):
                    return None
                return dict(edge='near' if edge else 'far', frame=f, det_index=i,
                            error_boxes=error, box=best.tolist(), group=tip.group)
        return None

    def assess(self, rows):
        c = self.c
        if len(rows) < self.tracking['minimum_tracklet_observations']:
            return dict(reason='short')
        q = np.array([self.uv[o.index] for o in rows])
        delta = q[-1,1]-q[0,1]
        edge = int(delta < 0)
        data = dict(first=rows[0].frame, last=rows[-1].frame, progress=float(delta))
        if abs(delta) < 1-2*c['edge_max_roi_distance']:
            return dict(data, reason='partial')
        t = np.array([o.frame for o in rows])
        gap = np.diff(t)
        step = np.linalg.norm(np.diff(q, axis=0), axis=1)/gap
        data.update(max_step=float(step.max()), worst_step_frame=int(t[step.argmax()+1]))
        progress = q[:,1]*np.sign(delta)
        if step.max()>c['max_step'] or max(np.maximum.accumulate(progress)-progress)>c['max_reverse']:
            return dict(data, reason='motion_jump')
        if gap.max()>c['join_max_frames'] or 1-len(rows)/(t[-1]-t[0]+1)>c['max_missing_fraction']:
            return dict(data, reason='insufficient_coverage')
        for i, (a, b) in enumerate(zip(rows, rows[1:])):
            if a.feature@b.feature < c['minimum_step_similarity']:
                return dict(data, reason='appearance_change', frame=b.frame)
            if b.frame-a.frame>1:
                window = c['fit_window']
                left = self.reference(rows[max(0,i+1-window):i+1])
                right = self.reference(rows[i+1:i+1+window])
                if not left or not right:
                    return dict(data, reason='obscured_gap', frame=b.frame)
                left, right = np.stack(left), np.stack(right)
                match = left @ right.T
                if min(np.median(match.max(axis=0)),np.median(match.max(axis=1))) < c['join_min_similarity']:
                    return dict(data, reason='appearance_change', frame=b.frame)
        data.update(entry=self.boundary(rows[::-1], edge), exit=self.boundary(rows, 1-edge))
        return dict(data, reason='eligible' if data['entry'] and data['exit'] else 'unverified_crossing')

    def reference(self, rows):
        return [o.feature for o in rows if clean_crop(o,self.frames[o.frame],self.tracking)]

    def model(self, rows):
        window = self.c['fit_window']
        recent = rows[-window:]
        valid = [o for o in recent if clean_crop(o,self.frames[o.frame],self.tracking)]
        if len(valid)>=self.c['minimum_clean_fit'] and len(recent)<window:
            recent = valid
        return predict(recent,self.uv,window)

    def extend(self, chains, nodes, owners):
        """Revisit weak detections on both ends. All boxes remain occlusion context."""
        choices, details = [], {}
        c = self.c
        for key, chain in chains.items():
            for reverse in (False, True):
                rows = chain[::-1] if reverse else chain
                if len(rows)<self.tracking['minimum_tracklet_observations']:
                    continue
                tip = rows[-1]
                f = tip.frame + (-1 if reverse else 1)
                if not 0<=f<len(self.frames):
                    continue
                row = self.frames[f]
                redundant = redundant_measurements(row, self.tracking)
                free = [o for o in row if o.index not in owners and o.index not in redundant and o.index not in self.blocked
                        and o.group==tip.group]
                if not free:
                    continue
                _, model = self.model(rows)
                for o in free:
                    distance = np.linalg.norm(self.uv[o.index]-model(f))
                    app = float(tip.feature@o.feature)
                    if distance>c['extension_error'] or app<c['extension_min_similarity']:
                        continue
                    if iou(tip.box,o.box)<self.tracking['continuity_min_iou']:
                        continue
                    score = self.cost(distance/c['extension_error'], app)
                    if score<c['join_max_cost']:
                        choices.append((score, (key, reverse), o.index))
                        details[o.index] = o
        for (key, reverse), idx, score in unique_pairs(choices, c['join_margin']):
            chain = chains[key]
            node = nodes[owners[chain[0 if reverse else -1].index]]
            o = details[idx]
            for rows in (chain, node.observations):
                if reverse:
                    rows.insert(0, o)
                else:
                    rows.append(o)
            owners[idx] = node.id
            self.changes.append(dict(action='extend', vehicle=key, observation=idx,
                                     frame=o.frame, cost=score))

    def cost(self, error, similarity):
        weight = self.c['appearance_weight']
        return float((1-weight)*error + weight*(1-np.clip(similarity,0,1)))

    def fill(self, chains, nodes, owners):
        """Recover only real, unclaimed boxes supported from both sides."""
        c = self.c
        choices, details = [], {}
        for key, rows in chains.items():
            for i, (a,b) in enumerate(zip(rows,rows[1:]),1):
                if b.frame-a.frame<=1 or min(i,len(rows)-i)<c['minimum_clean_fit']:
                    continue
                _, left = self.model(rows[:i])
                _, right = self.model(rows[i:][::-1])
                for f in range(a.frame+1,b.frame):
                    row = self.frames[f]
                    redundant = redundant_measurements(row,self.tracking)
                    for o in row:
                        if o.group!=a.group or o.index in owners or o.index in redundant or o.index in self.blocked:
                            continue
                        distance = max(np.linalg.norm(self.uv[o.index]-model(f)) for model in (left,right))
                        app = min(float(o.feature@v.feature) for v in (a,b))
                        if distance>c['join_error'] or app<c['extension_min_similarity']:
                            continue
                        cost = self.cost(distance/c['join_error'],app)
                        if cost<c['join_max_cost']:
                            choices.append((cost,(key,f),o.index))
                            details[key,f,o.index] = (o,owners[a.index])
        for (key,f),idx,cost in unique_pairs(choices,c['join_margin']):
            o,source = details[key,f,idx]
            owners[idx] = source
            for rows in (nodes[source].observations,chains[key]):
                rows.append(o)
                rows.sort(key=lambda obs:obs.frame)
            self.changes.append(dict(action='fill',vehicle=key,observation=idx,frame=f,cost=cost))

    def join(self, chains, nodes, owners, identity, links, events, duplicates_only=False):
        c = self.c
        candidates, evidence = [], {}
        supported = {k:r for k,r in chains.items()
                     if len(r)>=self.tracking['minimum_tracklet_observations']}
        for key, rows in supported.items():
            a = rows[-1]
            for target, following in supported.items():
                b = following[0]
                gap = b.frame-a.frame
                if not 1-self.tracking['continuity_max_gap_frames']<=gap<=c['join_max_frames'] or a.group!=b.group:
                    continue
                # A change from a full rider box to a nested scooter box may
                # produce two short-lived IDs on the same wheels.
                overlap = [o for o in rows if o.frame>=b.frame]
                if bool(overlap)!=duplicates_only:
                    continue
                if overlap:
                    other = {o.frame:o for o in following if o.frame<=a.frame}
                    if len(overlap)<2 or len(other)!=len(overlap) or any(
                            o.frame not in other or not equivalent(o,other[o.frame],self.tracking)
                            for o in overlap):
                        continue
                    if len(rows)-len(overlap)<self.tracking['minimum_tracklet_observations']:
                        continue
                    if any(owners[o.index]!=owners[a.index] for o in overlap) or len(nodes[owners[a.index]].observations)<=len(overlap):
                        continue
                va, fa = self.model(rows)
                vb, fb = self.model(following[::-1])
                if va[1]*vb[1]<=0 or min(abs(va[1]),abs(vb[1]))<c['minimum_progress']:
                    continue
                error = max(np.linalg.norm(fa(f)-fb(f)) for f in (a.frame,b.frame))
                if error>c['join_error']:
                    continue
                # Compare clean observations from the two sides of the gap.
                left = self.reference(rows[-c['fit_window']:])
                right = self.reference(following[:c['fit_window']])
                if not left or not right:
                    continue
                similarity = float(np.median(np.stack(left)@np.stack(right).T))
                if similarity<c['join_min_similarity']:
                    continue
                cost = self.cost(error/c['join_error'], similarity)
                if cost>=c['join_max_cost']:
                    continue
                candidates.append((cost, key, target))
                evidence[key,target] = dict(action='join', source=owners[a.index], target=owners[b.index],
                    before=a.frame, after=b.frame, error=float(error), similarity=similarity, cost=cost,
                    duplicates=[o.index for o in overlap])
        # Do not jump over a compatible observed intermediate fragment.
        edges = {(a,b) for _,a,b in candidates}
        candidates = [(cost,a,b) for cost,a,b in candidates
                      if not any((a,k) in edges and (k,b) in edges for k in supported)]
        # Apply a disjoint set per round so each new track is rechecked before further use.
        used = set()
        for key,target,_ in unique_pairs(candidates, c['join_margin']):
            if key in used or target in used:
                continue
            used.update((key,target))
            item = evidence[key,target]
            if item['duplicates']:
                node = nodes[item['source']]
                for idx in item['duplicates']:
                    self.blocked.add(idx)
                    del owners[idx]
                node.observations = [o for o in node.observations if o.index not in self.blocked]
                item['before'] = node.last.frame
            links[item['source']] = item['target']
            events.append(dict(source=item['source'], frame=item['before']+1,
                               reason='two_way_projected_recovery', recovery_trigger=True))
            for o in chains[target]:
                identity[owners[o.index]] = key
            chains[key] = [o for o in chains[key] if o.index in owners] + chains.pop(target)
            self.changes.append(item)


    def run(self, nodes, owners, identity, links, events):
        rounds = []
        index = {n.id:n for n in nodes}
        for number in range(1, self.c['max_rounds']+1):
            chains = defaultdict(list)
            for row in self.frames:
                for o in row:
                    if o.index in owners and identity[owners[o.index]] not in self.locked:
                        chains[identity[owners[o.index]]].append(o)
            verdict = {k:self.assess(r) for k,r in chains.items()}
            claims = defaultdict(list)
            for k, item in verdict.items():
                if item['reason']=='eligible':
                    for side in ('entry','exit'):
                        edge = item[side]
                        claims[edge['frame'],edge['group']].append((k,edge['box']))
            for group in claims.values():
                for k,box in group:
                    if any(k!=other and iou(box,b)>=self.tracking['continuity_min_iou'] for other,b in group):
                        verdict[k]['reason']='competing_crossing'
            new = []
            for k,item in verdict.items():
                if item['reason']!='eligible':
                    continue
                for edge in (item['entry'],item['exit']):
                    self.reserved_boxes.append((edge['frame'],edge['group'],np.array(edge['box'])))
                self.locked[k] = dict(item, round=number, observations=[o.index for o in chains.pop(k)])
                new.append(k)
            start = len(self.changes)
            if number<self.c['max_rounds']:
                self.join(chains,index,owners,identity,links,events,duplicates_only=True)
                # Exhaust adjacent observations before bridging any gap.
                while True:
                    previous = len(owners)
                    self.extend(chains,index,owners)
                    if previous == len(owners):
                        break
                self.join(chains,index,owners,identity,links,events)
                self.fill(chains,index,owners)
            rounds.append(dict(round=number, locked=new, remaining=len(chains),
                               changes=self.changes[start:], decisions=verdict))
            if start==len(self.changes):
                break
        for key,item in self.locked.items():
            assert sorted(item['observations'])==sorted(i for i,n in owners.items() if identity[n]==key)
        return dict(rounds=rounds, locked=self.locked, unresolved={k:verdict[k] for k in chains},
                    stop='round_limit' if number==self.c['max_rounds'] else 'no_more_matches')


def prune_short(nodes, owners, identity, links, minimum):
    """Apply the minimum to final identities across all fragments and gaps."""
    by_vehicle = defaultdict(list)
    for obs, fragment in owners.items():
        by_vehicle[identity[fragment]].append(obs)
    removed = {k:rows for k,rows in by_vehicle.items() if len(rows)<minimum}
    for rows in removed.values():
        for obs in rows:
            del owners[obs]
    nodes[:] = [n for n in nodes if identity[n.id] not in removed]
    for fragment in list(identity):
        if identity[fragment] in removed:
            del identity[fragment]
            links.pop(fragment,None)
    return removed


def refine(frames, polygon, db, config, out, manifest, nodes, owners, identity, links, events):
    if 'passes' not in config['tracking']:
        return
    report = Passes(frames,polygon,db,config).run(nodes,owners,identity,links,events)
    minimum = config['tracking']['minimum_tracklet_observations']
    removed = prune_short(nodes,owners,identity,links,minimum)
    for key in removed:
        del report['unresolved'][key]
    report['removed_short'] = removed
    manifest['removed_short_tracks'] = len(removed)
    manifest['removed_short_observations'] = sum(map(len,removed.values()))
    dump(out/'passes.json', report)
    manifest['passes'] = dict(locked_by_round=[len(r['locked']) for r in report['rounds']],
                              locked=len(report['locked']), unresolved=len(report['unresolved']),
                              stop=report['stop'])
