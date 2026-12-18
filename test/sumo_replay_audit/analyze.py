"""Offline error decomposition and review figure; never issues a policy verdict."""
import argparse
from bisect import bisect_left
from collections import defaultdict
import copy
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from audit import stats, write


def point_at(pts,t):
    ts=[p['time_s'] for p in pts]
    i=bisect_left(ts,t)
    if i<len(ts) and ts[i]==t:
        return pts[i]
    if not i or i==len(ts):
        return None
    a,b=pts[i-1],pts[i]
    f=(t-ts[i-1])/(ts[i]-ts[i-1])
    return {k:a[k]+f*(b[k]-a[k]) for k in ('x_m','y_m')}


def deltas(reference,actual):
    # Identity is the commanded source vehicle + physical-time key, not row order.
    a={(v,p['requested_time_s']):p for v,rows in reference.items() for p in rows}
    b={(v,p['requested_time_s']):p for v,rows in actual.items() for p in rows}
    common=a.keys()&b.keys()
    return dict(missing=len(a.keys()-b.keys()),extra=len(b.keys()-a.keys()),
        time_error_s=stats([abs(b[k]['time_s']-a[k]['time_s']) for k in common]),
        position_error_m=stats([math.hypot(b[k]['x_m']-a[k]['x_m'],b[k]['y_m']-a[k]['y_m']) for k in common]))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--directory',type=Path,required=True)
    p.add_argument('--inject-position-m',type=float,required=True)
    p.add_argument('--inject-time-s',type=float,required=True)
    p.add_argument('--omit-id',required=True)
    args=p.parse_args();d=args.directory
    s=json.loads((d/'source.json').read_text())
    replay=json.loads((d/'replay-a.json').read_text())
    summary=json.loads((d/'summary-a.json').read_text())
    step=json.loads((d/'arguments.json').read_text())['step_s']
    net=ET.parse(d/'net.xml'); demand=ET.parse(d/'routes.rou.xml')
    lanes={v.get('id'):[list(map(float,p.split(','))) for p in v.get('shape').split()] for v in net.findall('.//lane')}
    vehicles={v.get('id'):v.attrib for v in demand.findall('vehicle')}
    routes={v.get('id'):v.get('edges') for v in demand.findall('route')}
    grouped=defaultdict(list)
    for r in s['observations']: grouped[str(r['flag'])].append(r)
    h=(s['run']['calibration']['aerial_grid_height']-1)*s['run']['calibration']['grid_meters']
    w=(s['run']['calibration']['aerial_grid_width']-1)*s['run']['calibration']['grid_meters']
    ox,oy=map(float,net.find('location').get('netOffset').split(','))
    report=dict(lane_vertex_counts={k:len(v) for k,v in lanes.items()},
        junctions=[j.attrib for j in net.findall('junction')],connection_count=len(net.findall('connection')),vehicles={})
    fig,axes=plt.subplots(2,len(grouped),figsize=(12,10),constrained_layout=True)
    for col,(v,rows) in enumerate(grouped.items()):
        dims=s['metric_summaries']['ttc']['parameters']['vehicle_dimensions_by_class'][str(rows[0]['classid'])]
        old=[]
        for o in s['free_fcd'][v]:
            a=math.radians(float(o['angle'])-90)
            old.append(dict(time_s=o['time_s'],x_m=float(o['x'])-ox-dims['length_m']/2*math.cos(a),
                            y_m=h-float(o['y'])+oy-dims['length_m']/2*math.sin(a)))
        distances=[];new_common=[];plot_times=[]
        for r in rows:
            t=r['physical_time_seconds'];o=point_at(old,t)
            if not 0<=r['center_x_m']<=w or not 0<=r['center_y_m']<=h or o is None:
                continue
            if not 0<=o['x_m']<=w or not 0<=o['y_m']<=h:
                continue
            distances.append(math.hypot(o['x_m']-r['center_x_m'],o['y_m']-r['center_y_m']))
            n=point_at(replay[v],t)
            if n is not None:
                new_common.append(math.hypot(n['x_m']-r['center_x_m'],n['y_m']-r['center_y_m']))
            plot_times.append(t)
        velocities=[];rates=[]
        for a,b in zip(rows,rows[1:]):
            dt=b['physical_time_seconds']-a['physical_time_seconds']
            velocities.append(((b['center_x_m']-a['center_x_m'])/dt,(b['center_y_m']-a['center_y_m'])/dt))
            rates.append(math.remainder(b['safety_heading_rad']-a['safety_heading_rad'],math.tau)/dt)
        maxjump=max(math.dist(a,b) for a,b in zip(velocities,velocities[1:]))
        maxratejump=max(abs(a-b) for a,b in zip(rates,rates[1:]))
        first,last=rows[0],rows[-1]
        dx=last['center_x_m']-first['center_x_m'];dy=last['center_y_m']-first['center_y_m']
        chord=[abs(dx*(r['center_y_m']-first['center_y_m'])-dy*(r['center_x_m']-first['center_x_m']))/math.hypot(dx,dy) for r in rows]
        lane=routes[vehicles[v]['route']]+'_'+vehicles[v]['departLane']
        a,b=lanes[lane][0],lanes[lane][-1]
        dx,dy=b[0]-a[0],b[1]-a[1]
        deviation=[abs(dx*(h-r['center_y_m']+oy-a[1])-dy*(r['center_x_m']+ox-a[0]))/math.hypot(dx,dy) for r in rows]
        report['vehicles'][v]=dict(free_recomputed_position_m=stats(distances),
            replay_on_same_free_paired_samples_m=stats(new_common),assigned_lane=lane,
            deviation_from_endpoint_chord_m=stats(chord),deviation_from_assigned_lane_line_m=stats(deviation),
            max_interpolated_path_speed_mps=max(math.hypot(*a) for a in velocities),
            adjacent_velocity_jump_mps=maxjump,linear_resampling_position_bound_m=step/4*maxjump,
            adjacent_heading_rate_jump_radps=maxratejump,linear_resampling_heading_bound_rad=step/4*maxratejump)
        ax=axes[0,col]
        ax.plot([r['center_x_m'] for r in rows],[r['center_y_m'] for r in rows],label='SSAS observed',color='#152c54',lw=2.5)
        ax.plot([r['x_m'] for r in replay[v]],[r['y_m'] for r in replay[v]],label='SUMO controlled replay',color='#00a398',ls='--')
        ax.plot([r['x_m'] for r in old],[r['y_m'] for r in old],label='Existing free simulation',color='#e47c20')
        ax.plot([p[0]-ox for p in lanes[lane]],[h-p[1]+oy for p in lanes[lane]],label='Assigned lane line',color='gray',ls=':')
        ax.annotate(v,(first['center_x_m'],first['center_y_m']),color='white',bbox=dict(facecolor='red',edgecolor='white',pad=3))
        ax.set_title('Vehicle '+v);ax.set_xlabel('Canonical X (m)');ax.set_ylabel('Canonical Y (m)')
        ax.invert_yaxis();ax.set_aspect('equal',adjustable='datalim');ax.legend(fontsize=8);ax.grid(alpha=.2)
        ax=axes[1,col]
        pairs=json.loads((d/f'paired-{v}-a.json').read_text())
        ax.plot(plot_times,distances,label='Free simulation (existing paired set)',color='#e47c20')
        ax.plot([r['time_s'] for r in pairs if 'position_error_m' in r],
                [r['position_error_m'] for r in pairs if 'position_error_m' in r],label='Controlled replay',color='#00a398')
        ax.set_yscale('log');ax.set_xlabel('Observed physical time (s)');ax.set_ylabel('Position error (m, log scale)')
        ax.grid(alpha=.2);ax.legend(fontsize=8)
    fig.suptitle('Isolated replay measurements — no acceptance verdict',fontsize=15)
    fig.savefig(d/'comparison.png',dpi=160);plt.close(fig)
    shifted=copy.deepcopy(replay)
    for points in shifted.values():
        for r in points:r['time_s']+=args.inject_time_s
    position=copy.deepcopy(replay)
    for points in position.values():
        for r in points:r['x_m']+=args.inject_position_m
    missing={v:rows for v,rows in replay.items() if v!=args.omit_id}
    report['injected_measurements']=dict(parameters=vars(args),time_shift=deltas(replay,shifted),
                                        position_shift=deltas(replay,position),omitted_vehicle=deltas(replay,missing))
    write(d/'differences.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2,default=str))


if __name__=='__main__': main()
