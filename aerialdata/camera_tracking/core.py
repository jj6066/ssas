"""Forward identity tracking with event-triggered, local offline recovery.

No database, site, path, detector, or SSAS imports. All decision gates are supplied.
"""
from bisect import bisect_right
import numpy as np
from .common import Tracklet
from .assignment import margins, components
from .matching import association_cost, clean_crop, prediction, plausible_continuation, geometry_evidence
from .recovery import frame_index
from .occlusion import recovery_candidate,replay
from .measurements import redundant_measurements


def confident(record, config):
    return min(record['row_margin'], record['column_margin'],
               record['global_margin'] if record['global_margin'] is not None else np.inf
               ) >= config['ambiguity_margin']


def foreground_overlap(track, frame, observations, assignments, config):
    box=prediction(track,frame,config)
    area = float(np.prod(box[2:] - box[:2]))
    if area <= 0:
        return False
    for other in observations:
        # A credible continuation not assigned to another identity is not
        # independent evidence of an occluding object. A genuinely different,
        # assigned vehicle can still supply foreground evidence.
        owner=assignments.get(other.index)
        if owner is None or owner==track.id:
            continue
        if other.box[3] <= box[3]:
            continue
        intersection = np.maximum(0, np.minimum(box[2:], other.box[2:]) -
                                  np.maximum(box[:2], other.box[:2])).prod()
        if intersection / area >= config['max_foreground_overlap']:
            return True
    return False


def forward_track(frames, config, audit=None):
    nodes, events, assignments = [], [], {}
    live, pending = {}, {}
    for frame, observations in enumerate(frames):
        for key, node in list(live.items()):
            if frame - node.last.frame > config['continuity_max_gap_frames']:
                pending[key]=pending.get(key,'visibility_gap_requires_confirmation')
                events.append(dict(frame=frame, source=key, reason=pending[key],
                                   last_observed_frame=node.last.frame,recovery_trigger=True))
                del live[key]
        redundant=redundant_measurements(observations,config)
        if audit is not None:
            audit.extend(dict(frame=frame,observation=k,decision='redundant_low_confidence_measurement',duplicate_of=v) for k,v in redundant.items())
        remaining = {o.index: o for o in observations if o.index not in redundant}
        # Active identities have first claim; missed identities cannot steal them.
        pools = [[k for k,n in live.items() if n.last.frame == frame-1],
                 [k for k,n in live.items() if n.last.frame < frame-1]]
        matched = set()
        reserved = set()
        for keys in pools:
            candidates = [o for o in remaining.values() if o.index not in reserved]
            if not keys or not candidates:
                continue
            costs = np.array([[association_cost(live[k], o, config)
                               for o in candidates] for k in keys])
            _, evidence = margins(costs, config['unmatched_cost'])
            accepted = [e for e in evidence if confident(e, config)]
            for e in accepted:
                node, obs = live[keys[e['row']]], candidates[e['col']]
                g=geometry_evidence(node,obs,config)
                similarity=float(np.mean(np.stack(node.gallery)@obs.feature))
                if audit is not None:
                    audit.append(dict(frame=frame,source=node.id,observation=obs.index,
                                      decision='accepted',**g,similarity=similarity,**e))
                node.observations.append(obs)
                if clean_crop(obs, observations, config) and similarity>=config['active_similarity']:
                    node.gallery.append(obs.feature.copy())
                    if len(node.gallery) > config['gallery_size']:
                        del node.gallery[1]  # preserve the clean seed
                assignments[obs.index] = node.id
                remaining.pop(obs.index)
                matched.add(node.id)
                if pending.pop(node.id,None) is not None:
                    events.append(dict(frame=frame,source=node.id,reason='ambiguity_resolved_forward',recovery_trigger=False))
            reliable_rows = {e['row'] for e in accepted}
            for row, key in enumerate(keys):
                viable=np.flatnonzero(costs[row]<config['unmatched_cost'])
                if row not in reliable_rows and len(viable):
                    if key not in pending:
                        events.append(dict(frame=frame,source=key,reason='association_ambiguity_hold',recovery_trigger=False))
                    pending[key] = 'association_ambiguity'
                    reserved.update(candidates[j].index for j in viable)
                if row not in reliable_rows and audit is not None:
                    audit.append(dict(frame=frame,source=key,decision='unmatched',
                                      candidates=[dict(observation=o.index,cost=None if not np.isfinite(costs[row,j]) else float(costs[row,j]),
                                                       **geometry_evidence(live[key],o,config))
                                                  for j,o in enumerate(candidates) if o.group==live[key].last.group]))
        for key, node in list(live.items()):
            if key in matched:
                continue
            overlap = foreground_overlap(node, frame, observations, assignments, config)
            # Geometric overlap is a hypothesis, not labelled occlusion truth.
            if overlap:
                pending[key] = 'suspected_foreground_occlusion'
            if overlap:
                events.append(dict(frame=frame, source=key, reason=pending[key],
                                   last_observed_frame=node.last.frame,
                                   recovery_trigger=True))
                del live[key]  # freeze gallery; require offline confirmation
        for obs in remaining.values():
            if obs.index in reserved or obs.confidence < config['birth_confidence'] or not clean_crop(obs, observations, config):
                continue
            node = Tracklet(len(nodes)+1, [obs], [obs.feature.copy()])
            nodes.append(node)
            live[node.id] = node
            assignments[obs.index] = node.id
    return nodes, events, assignments, pending


def recover_local(nodes, frames, pending, config):
    """Only triggered source endpoints may invoke forward/backward replay.

All detections, including unassigned competitors, participate in replay.
One predecessor/successor and chronological edges prevent duplicate identities.
"""
    index = frame_index(nodes, [o for frame in frames for o in frame])
    owners={o.index:n.id for n in nodes for o in n.observations}
    starts = sorted((n.first.frame, i) for i,n in enumerate(nodes))
    start_frames = [f for f,_ in starts]
    costs = np.full((len(nodes), len(nodes)), np.inf)
    audit = []
    for i, a in enumerate(nodes):
        if a.id not in pending or len(a.observations) < config['minimum_tracklet_observations']:
            continue
        lo = bisect_right(start_frames, a.last.frame)
        hi = bisect_right(start_frames, a.last.frame + config['offline_max_gap_frames'])
        for _, j in starts[lo:hi]:
            b = nodes[j]
            if b.first.group != a.last.group or len(b.observations) < config['minimum_tracklet_observations']:
                continue
            record = dict(source=a.id, target=b.id, trigger=pending[a.id],
                          first_missing_frame=a.last.frame+1, reappearance_frame=b.first.frame)
            models,evidence = recovery_candidate(a,b,config)
            if models is None:
                audit.append(dict(record,**{k:v for k,v in evidence.items() if k not in record}))
                continue
            forward,forward_rejection = replay(a,b,index,config,models,owners)
            backward,backward_rejection = replay(a,b,index,config,models,owners,backward=True)
            record.update(evidence, forward_confirmed=forward, backward_confirmed=backward,
                          forward_rejection=forward_rejection,backward_rejection=backward_rejection)
            record['status'] = 'candidate' if forward and backward else 'rejected_replay'
            audit.append(record)
            if forward and backward:
                costs[i,j] = evidence['cost']
    links = {}
    for rr, cc in components(costs):
        _, evidence = margins(costs[np.ix_(rr,cc)], config['offline_unmatched_cost'])
        for e in evidence:
            if confident(e, config):
                links[nodes[rr[e['row']]].id] = nodes[cc[e['col']]].id
    for row in audit:
        if row['status'] == 'candidate':
            row['status'] = ('accepted' if links.get(row['source']) == row['target']
                             else 'unresolved_competition_or_unmatched_cost')
    incoming = set(links.values())
    if len(incoming) != len(links):
        raise AssertionError('Multiple predecessors')
    identity = {}
    next_id = 1
    for node in nodes:
        if node.id in incoming:
            continue
        current = node.id
        while True:
            if current in identity:
                raise AssertionError('Cycle or duplicate identity')
            identity[current] = next_id
            if current not in links:
                break
            current = links[current]
        next_id += 1
    if len(identity) != len(nodes):
        raise AssertionError('Missing identity membership')
    return identity, links, audit
